import json
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path

import structlog

from ripple_contracts.models import ModelParam
from ripple_contracts.settings import Settings
from ripple_data.errors import DataError
from ripple_data.factory import open_sqlite_kb
from ripple_data.kb.store import SqliteKB
from ripple_data.killtest.amendment_runner import past_quantiles, recorder
from ripple_data.killtest.amendment_store import (
    AMENDMENT_HEADER,
    freeze_amendment,
    run_amendment,
)
from ripple_data.killtest.blocks import GraphSource, development_block, frozen_block
from ripple_data.killtest.dataset import Candidate, DaySets, HubDayBuilder, Observed
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.forward_runner import ForwardInputs, freeze_forward, run_forward
from ripple_data.killtest.forward_store import FORWARD_FILE, FROZEN_HEADER
from ripple_data.killtest.holdout_file import (
    HOLDOUT_FILE,
    HoldoutAlreadyScoredError,
    Reservation,
    reserve_holdout,
    stored_holdout,
)
from ripple_data.killtest.judged_offline import PILOT
from ripple_data.killtest.judged_runner import judged_inputs, pilot_summary, run_judged
from ripple_data.killtest.judged_store import JUDGED_HEADER
from ripple_data.killtest.models import Options
from ripple_data.killtest.params import fitted_params
from ripple_data.killtest.placebo import PLACEBO_DRAWS, placebo_mappings
from ripple_data.killtest.rendering import write_reports
from ripple_data.killtest.report import INTEGRITY, VERSION, KillReport, block_json, report_json
from ripple_data.killtest.table import fitted_table
from ripple_data.market.prices import load_panel
from ripple_data.seeding.files import SeedFiles

VERSION_1_FILE = "kill_test_v1.json"

log = structlog.get_logger("ripple_data.killtest")


__all__ = ["HOLDOUT_FILE", "HoldoutAlreadyScoredError", "reserve_holdout", "run_killtest"]


@dataclass(frozen=True)
class RunOptions:
    draws: int | None = None
    freeze_forward: bool = False
    forward_header: str = FROZEN_HEADER
    amendment_header: str = AMENDMENT_HEADER
    judged_header: str | None = JUDGED_HEADER


@dataclass(frozen=True)
class Context:
    ids: list[str]
    hubs: set[str]
    builder: HubDayBuilder
    sets: DaySets
    source: GraphSource


def context_of(kb: SqliteKB, seed_dir: Path) -> Context:
    entities = kb.list_entities()
    ids = [e.entity_id for e in entities]
    builder = HubDayBuilder(load_panel(kb.market), entities, SeedFiles(seed_dir).earnings_days())
    return Context(
        ids=ids,
        hubs={e.entity_id for e in entities if e.is_hub},
        builder=builder,
        sets=builder.day_sets(),
        source=GraphSource(ids, kb.edges_between(ids)),
    )


def check_development(development: list[Candidate], version_1: Path) -> None:
    if not version_1.is_file():
        log.warning("version_1_report_missing", path=str(version_1))
        return
    body = json.loads(version_1.read_text("utf-8"))
    expected = [(d["hub"], d["date"]) for d in body["result"]["days"]]
    found = [(hub, day.isoformat()) for _, hub, day in development]
    if found != expected:
        raise DataError("the development days differ from the 40 days of version 1")


def _holdout(
    context: Context,
    development: Observed,
    mappings: list[dict[str, str]],
    params: list[ModelParam],
) -> dict[str, object]:
    observed = context.builder.observe_all(context.sets.holdout)
    block = frozen_block("holdout", observed, development.days, context.source, mappings)
    return {
        "version": VERSION,
        "scored_at": datetime.now(UTC).isoformat(),
        "integrity": INTEGRITY,
        "development_days": [d.hub_day.day.isoformat() for d in development.days],
        "frozen_parameters": [p.model_dump(mode="json") for p in params],
        "current_edges": len(context.source.current),
        "block": block_json(block),
    }


def forward_inputs(kb: SqliteKB, context: Context) -> ForwardInputs:
    ids = context.ids
    return ForwardInputs(
        builder=context.builder,
        ids=ids,
        hubs=context.hubs,
        past=context.sets.development + context.sets.holdout,
        forward=context.sets.forward,
        source=GraphSource(ids, context.source.current, as_of=lambda d: kb.edges_between(ids, d)),
    )


@dataclass(frozen=True)
class ForwardBlocks:
    forward: dict[str, object]
    amendment: dict[str, object]
    judged: dict[str, object]


def _judged(inputs: ForwardInputs, report_dir: Path, options: RunOptions) -> dict[str, object]:
    block = run_judged(
        report_dir,
        lambda forward: judged_inputs(inputs, forward),
        options.forward_header,
        options.judged_header,
    )
    pilot = pilot_summary(report_dir, PILOT.file)
    return {**block, "pilot": pilot} if pilot is not None else block


def _forward(
    kb: SqliteKB, context: Context, report_dir: Path, holdout_done: bool, options: RunOptions
) -> ForwardBlocks:
    inputs = forward_inputs(kb, context)
    path = report_dir / FORWARD_FILE
    if options.freeze_forward:
        return ForwardBlocks(freeze_forward(inputs, path, holdout_done, options.draws), {}, {})
    block = run_forward(inputs, path, holdout_done, options.forward_header)
    amendment = run_amendment(
        report_dir,
        lambda forward: recorder(inputs, kb, forward),
        options.forward_header,
        options.amendment_header,
    )
    return ForwardBlocks(block, amendment, _judged(inputs, report_dir, options))


def holdout_candidates(stored: dict[str, object]) -> list[Candidate]:
    block = stored.get("block")
    result = block.get("result") if isinstance(block, dict) else None
    days = result.get("days") if isinstance(result, dict) else None
    if not isinstance(days, list):
        raise DataError("the stored holdout has no list of scored days")
    return [
        (float(d["score"]), str(d["hub"]), date.fromisoformat(str(d["date"])))
        for d in days
        if isinstance(d, dict)
    ]


def _score(
    kb: SqliteKB,
    seed_dir: Path,
    report_dir: Path,
    reservation: Reservation | None,
    options: RunOptions,
) -> KillReport:
    context = context_of(kb, seed_dir)
    check_development(context.sets.development, report_dir / VERSION_1_FILE)
    development = context.builder.observe_all(context.sets.development)
    mappings = placebo_mappings(context.ids, context.hubs, options.draws or PLACEBO_DRAWS)
    dev_block = development_block(development, context.source, mappings)
    fit = fit_all(development.days, context.source.graph(Options().alpha))
    params = fitted_params(fitted_table(fit))
    stored: dict[str, object] | None = None
    if reservation is not None:
        stored = _holdout(context, development, mappings, params)
        reservation.write(stored)
    else:
        stored = stored_holdout(report_dir / HOLDOUT_FILE)
    if stored is not None:
        context = replace(context, sets=replace(context.sets, holdout=holdout_candidates(stored)))
    found = _forward(kb, context, report_dir, stored is not None, options)
    fitted_at = datetime.now(UTC)
    kb.market.put_params(params, fitted_at.isoformat())
    edges = len(context.source.current)
    return KillReport(
        fitted_at,
        context.sets,
        dev_block,
        stored,
        found.forward,
        params,
        edges,
        found.amendment,
        found.judged,
    )


def freeze_forward_amendment(settings: Settings, seed_dir: Path, report_dir: Path) -> str:
    kb = open_sqlite_kb(settings)
    try:
        context = context_of(kb, seed_dir)
        stored = stored_holdout(report_dir / HOLDOUT_FILE)
        if stored is None:
            raise DataError("v2.2 amends the forward set, which starts after the holdout")
        sets = replace(context.sets, holdout=holdout_candidates(stored))
        inputs = forward_inputs(kb, replace(context, sets=sets))
        return freeze_amendment(report_dir, lambda forward: past_quantiles(inputs, forward))
    finally:
        kb.close()


def run_killtest(
    settings: Settings,
    seed_dir: Path,
    report_dir: Path,
    *,
    holdout: bool = False,
    draws: int | None = None,
    freeze_forward: bool = False,
    forward_header: str = FROZEN_HEADER,
) -> dict[str, object]:
    options = RunOptions(draws, freeze_forward, forward_header)
    reservation = reserve_holdout(report_dir / HOLDOUT_FILE) if holdout else None
    kb = open_sqlite_kb(settings)
    try:
        report = _score(kb, seed_dir, report_dir, reservation, options)
    finally:
        if reservation is not None:
            reservation.release()
        kb.close()
    body = report_json(report)
    json_path, _ = write_reports(body, report_dir)
    log.info("killtest_done", holdout=report.holdout is not None, json=str(json_path))
    return body
