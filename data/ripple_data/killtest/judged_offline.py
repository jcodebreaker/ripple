from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import structlog

from ripple_contracts.judgement import FreezeManifest, manifest_hash
from ripple_data.errors import DataError
from ripple_data.killtest.dataset import Candidate
from ripple_data.killtest.forward_store import Json, store_lock
from ripple_data.killtest.judged_runner import JudgedInputs, fit_problem, score_row
from ripple_data.killtest.judged_seals import load_seals
from ripple_data.killtest.judged_store import (
    CANDIDATE_FILE,
    final_manifest,
    load_manifest,
    save_judged,
)
from ripple_data.killtest.judged_verdict import informed_rows, j_against_b1, means, scored

log = structlog.get_logger("ripple_data.killtest.judged")

CUTOFF = date(2026, 6, 30)
PILOT_DAYS: tuple[tuple[str, date], ...] = (
    ("meta", date(2026, 7, 1)),
    ("googl", date(2026, 7, 23)),
    ("amzn", date(2026, 7, 31)),
    ("nvda", date(2026, 8, 27)),
    ("meta", date(2026, 9, 9)),
    ("amzn", date(2026, 10, 19)),
    ("googl", date(2026, 10, 29)),
    ("nvda", date(2026, 11, 9)),
)
FIT_NOTE = (
    "Uses the v2.1 frozen fit, which was fitted on the 116 past days; these days are among them."
)
CANDIDATE_ONLY = (
    "outcomes on pilot and gauge days are scored only after the final judge manifest is "
    "committed; a candidate manifest is not enough"
)


@dataclass(frozen=True)
class OfflineSet:
    kind: str
    file: str
    seals_dir: str
    heading: str
    verdict: bool


PILOT = OfflineSet(
    kind="pilot",
    file="kill_test_judge_pilot.json",
    seals_dir="pilot_judgements",
    heading="Pilot (8 days, not a verdict, cannot support any claim)",
    verdict=True,
)
GAUGE = OfflineSet(
    kind="gauge",
    file="kill_test_judge_gauge.json",
    seals_dir="gauge_judgements",
    heading="Model has likely seen these days. Not a performance figure.",
    verdict=False,
)


def pilot_candidates(past: list[Candidate]) -> list[Candidate]:
    found = {(hub, day): (score, hub, day) for score, hub, day in past}
    missing = [f"{hub} {day}" for hub, day in PILOT_DAYS if (hub, day) not in found]
    if missing:
        raise DataError(f"pilot days that are not hub-move candidates: {missing}")
    return [found[key] for key in PILOT_DAYS]


def gauge_candidates(past: list[Candidate]) -> list[Candidate]:
    return sorted((c for c in past if c[2] <= CUTOFF), key=lambda c: c[2])


def allowed_freezes(report_dir: Path) -> list[FreezeManifest]:
    final = final_manifest(report_dir)
    if final is None:
        raise DataError(CANDIDATE_ONLY)
    candidate = load_manifest(report_dir / CANDIDATE_FILE)
    same = candidate is not None and candidate.judge == final.judge
    return [final, candidate] if same and candidate is not None else [final]


def _summary(rows: list[Json], verdict: bool) -> Json:
    informed = informed_rows(rows)
    body: Json = {"informed": means(informed), "all_days_row": means(scored(rows))}
    if verdict:
        body["j_vs_b1"] = j_against_b1(informed, "verdict")
    return body


def score_offline(
    report_dir: Path, chosen: OfflineSet, inputs: JudgedInputs, days: list[Candidate]
) -> Json:
    freezes = allowed_freezes(report_dir)
    path = report_dir / chosen.file
    with store_lock(path):
        if path.exists():
            raise DataError(f"{path} exists; the {chosen.kind} is scored once")
        seals = load_seals(report_dir / chosen.seals_dir, freezes)
        lacking = [f"{hub} {day}" for _, hub, day in days if (hub, day) not in seals.valid]
        if lacking:
            raise DataError(f"no valid sealed judgement for {chosen.kind} days {lacking}")
        records = [seals.valid[(c[1], c[2])] for c in days]
        mismatched = [r.day.isoformat() for r in records if fit_problem(r, inputs.fit)]
        if mismatched:
            raise DataError(f"hub baseline signs differ from the v2.1 frozen fit on {mismatched}")
        rows = [score_row(inputs, c, r, False) for c, r in zip(days, records, strict=True)]
        body: Json = {
            "kind": chosen.kind,
            "heading": chosen.heading,
            "scored_at": datetime.now(UTC).isoformat(),
            "manifest_sha256": manifest_hash(freezes[0]),
            "fit": FIT_NOTE,
            "summary": _summary(rows, chosen.verdict),
            "days": rows,
        }
        save_judged(path, body)
    log.warning("judged_offline_scored", kind=chosen.kind, path=str(path), days=len(rows))
    return body
