from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import structlog

from ripple_data.errors import DataError
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.dataset import MIN_NAMES, REGISTERED, Candidate, HubDayBuilder
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.forward import (
    FINAL_DAY,
    Frozen,
    forward_block,
    score_forward_day,
    thin_row,
)
from ripple_data.killtest.forward_store import (
    FORWARD_VERSION,
    FROZEN_HEADER,
    Json,
    fit_from_json,
    fit_json,
    header_digest,
    load_store,
    save_store,
    store_lock,
    stored_rows,
)
from ripple_data.killtest.matched import MATCHED_SEED, Bands, make_bands, matched_mappings
from ripple_data.killtest.models import DayObs, FloatArray, Options
from ripple_data.killtest.placebo import PLACEBO_DRAWS, PLACEBO_SEED, placebo_mappings
from ripple_data.killtest.ranges import centres, quantiles

log = structlog.get_logger("ripple_data.killtest.forward")

NOT_STARTED = "not started: the holdout must be scored first"
NOT_FROZEN = "not frozen: the forward file is missing; run `ripple-data killtest --freeze-forward`"


@dataclass(frozen=True)
class ForwardInputs:
    builder: HubDayBuilder
    ids: list[str]
    hubs: set[str]
    past: list[Candidate]
    forward: list[Candidate]
    source: GraphSource


def _sigma(builder: HubDayBuilder, day: DayObs) -> FloatArray:
    return np.array([builder.sigma_at(n, day.hub_day.day) for n in day.names], dtype=np.float64)


def _non_hubs(inputs: ForwardInputs) -> list[str]:
    return sorted(n for n in inputs.builder.names if n not in inputs.hubs)


def create_store(inputs: ForwardInputs, draws: int) -> Json:
    builder = inputs.builder
    observed = builder.observe_all(inputs.past)
    graph = inputs.source.graph(Options().alpha)
    fit = fit_all(observed.days, graph)
    found = [centres(d, graph, fit, _sigma(builder, d)) for d in observed.days]
    betas = {n: builder.beta_as_of(n, REGISTERED) for n in _non_hubs(inputs)}
    bands = make_bands(betas, REGISTERED.isoformat())
    return {
        "version": FORWARD_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "past_days": [
            {"hub": d.hub_day.hub, "date": d.hub_day.day.isoformat()} for d in observed.days
        ],
        "past_days_dropped_for_fewer_than_25_names": observed.thin,
        "fit": fit_json(fit),
        "range_quantiles": quantiles(found),
        "range_past_name_days": int(sum(c.y.size for c in found)),
        "bands": bands.to_json(),
        "placebo": {"draws": draws, "random_seed": PLACEBO_SEED, "matched_seed": MATCHED_SEED},
        "final_day": FINAL_DAY,
        "days": [],
    }


def frozen_from(store: Json, inputs: ForwardInputs) -> Frozen:
    body = store.get("placebo")
    draws = int(str(body.get("draws"))) if isinstance(body, dict) else PLACEBO_DRAWS
    stored_bands = store.get("bands")
    bands = Bands.from_json(stored_bands if isinstance(stored_bands, dict) else {})
    bands = bands.extended(_non_hubs(inputs), inputs.builder.first_beta)
    q = store.get("range_quantiles")
    return Frozen(
        fit=fit_from_json(store.get("fit")),
        quantiles={str(k): [float(x) for x in v] for k, v in q.items()}
        if isinstance(q, dict)
        else {},
        mappings={
            "random": placebo_mappings(inputs.ids, inputs.hubs, draws),
            "matched": matched_mappings(bands, draws),
        },
    )


def _score_one(inputs: ForwardInputs, candidate: Candidate, frozen: Frozen) -> Json:
    score, hub, day = candidate
    observed, gaps = inputs.builder.observe(hub, day, score)
    if len(observed.names) < MIN_NAMES:
        row = thin_row(observed)
    else:
        graph = inputs.source.graph(Options().alpha, day)
        sigma = _sigma(inputs.builder, observed)
        row = score_forward_day(observed, graph, inputs.source.edges(day), frozen, sigma, gaps)
    row["missing_names"] = inputs.builder.missing(day)
    return row


def _score_new(inputs: ForwardInputs, rows: list[Json], frozen: Frozen) -> int:
    done = {str(r.get("date")) for r in rows}
    scored = sum(1 for r in rows if not r.get("thin"))
    added = 0
    for candidate in inputs.forward:
        if candidate[2].isoformat() in done:
            continue
        if scored >= FINAL_DAY or not inputs.builder.ready(candidate[2]):
            break
        row = _score_one(inputs, candidate, frozen)
        rows.append(row)
        scored += 0 if row.get("thin") else 1
        added += 1
    rows.sort(key=lambda r: str(r.get("date")))
    return added


def _waiting(inputs: ForwardInputs, rows: list[Json]) -> list[Candidate]:
    stored = {str(r.get("date")) for r in rows}
    return [c for c in inputs.forward if c[2].isoformat() not in stored]


def _extra(store: Json, inputs: ForwardInputs, rows: list[Json]) -> Json:
    waiting = _waiting(inputs, rows)
    past = store.get("past_days")
    return {
        "registration": FORWARD_VERSION,
        "frozen_fit": store.get("fit"),
        "frozen_past_days": len(past) if isinstance(past, list) else 0,
        "range_quantiles": store.get("range_quantiles"),
        "range_past_name_days": store.get("range_past_name_days"),
        "bands": store.get("bands"),
        "candidates_not_scored_yet": len(waiting),
        "store_created_at": store.get("created_at"),
    }


def freeze_forward(inputs: ForwardInputs, path: Path, ready: bool, draws: int | None) -> Json:
    if not ready:
        raise DataError("the forward set is frozen only after the holdout is scored")
    with store_lock(path):
        if path.exists():
            raise DataError(f"{path} exists; the forward set is frozen once and never recreated")
        store = create_store(inputs, draws or PLACEBO_DRAWS)
        save_store(path, store)
    digest = header_digest(store)
    log.warning("forward_store_frozen", path=str(path), header_sha256=digest)
    status = f"frozen; pin header sha256 {digest} in the code before scoring"
    return forward_block([], {"status": status, "header_sha256": digest})


def run_forward(
    inputs: ForwardInputs, path: Path, ready: bool, header: str = FROZEN_HEADER
) -> Json:
    with store_lock(path):
        store = load_store(path, header)
        if store is None:
            status = NOT_FROZEN if ready else NOT_STARTED
            log.warning("forward_not_scored", path=str(path), status=status)
            return forward_block([], {"status": status})
        rows = stored_rows(store)
        added = (
            _score_new(inputs, rows, frozen_from(store, inputs)) if _waiting(inputs, rows) else 0
        )
        if added:
            store["days"] = rows
            save_store(path, store)
            log.info("forward_days_scored", added=added, total=len(rows))
    return forward_block(rows, _extra(store, inputs, rows))
