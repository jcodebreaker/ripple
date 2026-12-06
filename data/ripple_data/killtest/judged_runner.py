import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import structlog
from scipy.stats import rankdata

from ripple_contracts.judgement import FreezeManifest, SealedJudgement
from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.dataset import MIN_NAMES, Candidate
from ripple_data.killtest.forward import FINAL_DAY
from ripple_data.killtest.forward_runner import ForwardInputs, frozen_from
from ripple_data.killtest.forward_store import (
    FORWARD_FILE,
    FROZEN_HEADER,
    Json,
    load_store,
    store_lock,
    stored_rows,
)
from ripple_data.killtest.judged import (
    baseline_sign,
    day_arms,
    matched_links,
    reading,
    relabelled_links,
)
from ripple_data.killtest.judged_seals import Seals, load_seals
from ripple_data.killtest.judged_store import (
    CANDIDATE_FILE,
    JUDGED_FILE,
    JUDGED_HEADER,
    JUDGED_VERSION,
    MANIFEST_FILE,
    SEALS_DIR,
    final_manifest,
    first_day,
    judged_digest,
    load_judged,
    save_judged,
    seen_seals,
)
from ripple_data.killtest.judged_verdict import judged_block
from ripple_data.killtest.metrics import ndcg, spearman
from ripple_data.killtest.models import DayObs, Fit
from ripple_data.killtest.scramble import scramble_table, sector_json

log = structlog.get_logger("ripple_data.killtest.judged")

RANK_DIGITS = 1


@dataclass(frozen=True)
class JudgedInputs:
    ids: list[str]
    forward: list[Candidate]
    observe: Callable[[str, date, float], DayObs]
    edges: Callable[[date], list[Edge]]
    ready: Callable[[date], bool]
    fit: Fit
    mappings: list[dict[str, str]]


type InputsFactory = Callable[[Json], JudgedInputs]


def judged_inputs(inputs: ForwardInputs, forward_store: Json) -> JudgedInputs:
    frozen = frozen_from(forward_store, inputs)
    builder = inputs.builder
    return JudgedInputs(
        ids=inputs.ids,
        forward=inputs.forward,
        observe=lambda hub, day, score: builder.observe(hub, day, score)[0],
        edges=inputs.source.edges,
        ready=builder.ready,
        fit=frozen.fit,
        mappings=frozen.mappings["matched"],
    )


def _seal_fields(record: SealedJudgement) -> Json:
    created = record.model_created_at
    return {
        "hub": record.hub_id,
        "date": record.day.isoformat(),
        "seal_hash": record.seal_hash,
        "served_models": list(record.judgement_set.served_models),
        "model_created_at": None if created is None else created.isoformat(),
        "flags": [f.value for f in record.judgement_set.flags],
    }


def score_row(
    inputs: JudgedInputs, candidate: Candidate, record: SealedJudgement, with_scramble: bool
) -> Json:
    score, hub, day = candidate
    base = _seal_fields(record)
    observed = inputs.observe(hub, day, score)
    if len(observed.names) < MIN_NAMES:
        return {**base, "thin": True}
    edges = inputs.edges(day)
    found = reading(record)
    arms = day_arms(observed, inputs.ids, edges, inputs.fit, found)
    row: Json = {
        **base,
        "informed": found.informed,
        "n_names": len(observed.names),
        "names": list(observed.names),
        "ranks": {
            arm: [round(float(r), RANK_DIGITS) for r in rankdata(values)]
            for arm, values in arms.values.items()
        },
        "spearman": {arm: spearman(v, observed.y) for arm, v in arms.values.items()},
        "ndcg10": {arm: ndcg(v, observed.y) for arm, v in arms.values.items()},
        "theme": {
            "baseline_sign": found.baseline,
            "sector": sector_json(found.sector),
            "mean": found.theme_mean,
        },
        "links_judged": len(found.effects),
        "links_scored": matched_links(edges, hub, found.effects),
    }
    if found.informed and with_scramble:
        matched = relabelled_links(observed, inputs.ids, arms, inputs.mappings)
        row["scramble"] = scramble_table(arms.b1, arms.links, matched, observed.y)
    return row


def fit_problem(record: SealedJudgement, fit: Fit) -> str | None:
    if record.pack.baseline_sign != baseline_sign(fit, record.hub_id):
        return "carries a hub baseline sign that differs from the v2.1 frozen fit"
    return None


def informed_count(rows: list[Json]) -> int:
    return sum(1 for r in rows if r.get("informed") is True and not r.get("thin"))


def walk(
    inputs: JudgedInputs, rows: list[Json], seals: Seals, after: date
) -> tuple[int, str | None]:
    done = {str(r.get("date")) for r in rows}
    added = 0
    for candidate in sorted(inputs.forward, key=lambda c: c[2]):
        _, hub, day = candidate
        if day <= after or day.isoformat() in done:
            continue
        if informed_count(rows) >= FINAL_DAY:
            return added, f"final: {FINAL_DAY} informed days are scored"
        if not inputs.ready(day):
            return added, f"waiting for prices for {day.isoformat()}"
        problem = seals.problem(hub, day)
        if problem is not None:
            return added, f"the sealed judgement for {day.isoformat()} ({hub}) {problem}"
        record = seals.valid.get((hub, day))
        if record is None:
            return added, f"waiting for a sealed judgement for {day.isoformat()}"
        problem = fit_problem(record, inputs.fit)
        if problem is not None:
            return added, f"the sealed judgement for {day.isoformat()} ({hub}) {problem}"
        row = score_row(inputs, candidate, record, with_scramble=True)
        rows.append({**row, "recorded_at": datetime.now(UTC).isoformat()})
        added += 1
    return added, None


def _seal_entry(record: SealedJudgement) -> Json:
    return {"hub": record.hub_id, "date": record.day.isoformat(), "seal_hash": record.seal_hash}


def vanished(store: Json, rows: list[Json], seals: Seals) -> str | None:
    for entry in [*seen_seals(store), *rows]:
        hub, day, digest = entry.get("hub"), entry.get("date"), entry.get("seal_hash")
        try:
            record = seals.valid.get((str(hub), date.fromisoformat(str(day))))
        except ValueError:
            record = None
        if record is None or record.seal_hash != digest:
            return (
                f"the sealed judgement for {day} ({hub}) was seen on an earlier run and is "
                "no longer on the valid seal chain"
            )
    return None


def record_seen(store: Json, seals: Seals) -> bool:
    known = seen_seals(store)
    hashes = {str(entry.get("seal_hash")) for entry in known}
    added = [_seal_entry(r) for r in seals.valid.values() if r.seal_hash not in hashes]
    if added:
        store["seals_seen"] = sorted(
            [*known, *added], key=lambda e: (str(e.get("date")), str(e.get("hub")))
        )
    return bool(added)


def _not_registered(report_dir: Path) -> str:
    if (report_dir / CANDIDATE_FILE).is_file():
        return f"not registered: only a candidate manifest exists; {MANIFEST_FILE} is missing"
    return f"not registered: {MANIFEST_FILE} is missing"


def _extra(store: Json, seals: Seals, status: str | None) -> Json:
    found: Json = {
        "registration": JUDGED_VERSION,
        "manifest_sha256": store.get("manifest_sha256"),
        "first_day_after": store.get("first_day_after"),
        "store_created_at": store.get("created_at"),
        "unreadable_seals": seals.unreadable,
    }
    if status is not None:
        found["status"] = status
    return found


def _final(report_dir: Path) -> tuple[FreezeManifest | None, str | None]:
    try:
        freeze = final_manifest(report_dir)
    except DataError as error:
        return None, f"refused: {error}"
    return freeze, None if freeze is not None else _not_registered(report_dir)


def run_judged(
    report_dir: Path,
    factory: InputsFactory,
    forward_header: str = FROZEN_HEADER,
    header: str | None = JUDGED_HEADER,
) -> Json:
    freeze, refused = _final(report_dir)
    if freeze is None:
        return judged_block([], {"status": refused})
    path = report_dir / JUDGED_FILE
    with store_lock(path):
        store = load_judged(path, freeze, header)
        if store is None:
            return judged_block([], {"status": f"not registered: {JUDGED_FILE} is missing"})
        rows = stored_rows(store)
        if header is None:
            pin = f"frozen; pin JUDGED_HEADER {judged_digest(store)} before scoring"
            return judged_block(rows, {"status": pin})
        forward = load_store(report_dir / FORWARD_FILE, forward_header)
        if forward is None:
            return judged_block(rows, {"status": "waiting: the v2.1 forward store is missing"})
        seals = load_seals(report_dir / SEALS_DIR, [freeze])
        status = vanished(store, rows, seals)
        added = 0
        if status is None:
            seen = record_seen(store, seals)
            added, status = walk(factory(forward), rows, seals, first_day(freeze))
            if added or seen:
                store["days"] = sorted(rows, key=lambda r: str(r.get("date")))
                save_judged(path, store)
        if added:
            log.info("judged_days_scored", added=added, total=len(rows))
        if status is not None:
            log.warning("judged_blocked", status=status)
    return judged_block(rows, _extra(store, seals, status))


def pilot_summary(report_dir: Path, name: str) -> Json | None:
    path = report_dir / name
    if not path.is_file():
        return None
    body = json.loads(path.read_text("utf-8"))
    if not isinstance(body, dict):
        return None
    return {"heading": body.get("heading"), "summary": body.get("summary")}
