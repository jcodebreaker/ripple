from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ripple_contracts.judgement import JudgeManifest
from ripple_contracts.settings import Settings
from ripple_data.errors import DataError
from ripple_data.factory import open_sqlite_kb
from ripple_data.killtest.forward_store import FORWARD_FILE, Json, load_store
from ripple_data.killtest.holdout_file import HOLDOUT_FILE, stored_holdout
from ripple_data.killtest.judged_offline import (
    PILOT,
    OfflineSet,
    allowed_freezes,
    gauge_candidates,
    pilot_candidates,
    score_offline,
)
from ripple_data.killtest.judged_runner import judged_inputs
from ripple_data.killtest.judged_store import freeze_candidate, freeze_judged
from ripple_data.killtest.runner import context_of, forward_inputs, holdout_candidates
from ripple_data.killtest.tickets import hub_builder, ticket, write_tickets
from ripple_data.market.prices import load_panel
from ripple_data.seeding.files import SeedFiles


def tickets_dir(settings: Settings, pilot: bool) -> Path:
    return settings.db_path.parent / "forward" / ("pilot_tickets" if pilot else "tickets")


def detect_tickets(settings: Settings, seed_dir: Path, pilot: bool) -> list[Path]:
    kb = open_sqlite_kb(settings)
    try:
        builder = hub_builder(
            load_panel(kb.market), kb.list_entities(), SeedFiles(seed_dir).earnings_days()
        )
        sets = builder.day_sets()
        chosen = pilot_candidates(sets.development + sets.holdout) if pilot else sets.forward
        return write_tickets(tickets_dir(settings, pilot), [ticket(builder, c) for c in chosen])
    finally:
        kb.close()


def read_judge_manifest(path: Path) -> JudgeManifest:
    try:
        return JudgeManifest.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValidationError) as error:
        raise DataError(f"{path} is not a judge manifest: {error}") from error


def freeze_judge(report_dir: Path, judge_path: Path, candidate: bool) -> str:
    judge = read_judge_manifest(judge_path)
    now = datetime.now(UTC)
    if candidate:
        return str(freeze_candidate(report_dir, judge, now))
    return freeze_judged(report_dir, judge, now)


def score_judged_offline(
    settings: Settings, seed_dir: Path, report_dir: Path, chosen: OfflineSet
) -> Json:
    allowed_freezes(report_dir)
    forward = load_store(report_dir / FORWARD_FILE)
    stored = stored_holdout(report_dir / HOLDOUT_FILE)
    if forward is None or stored is None:
        raise DataError(
            "pilot and gauge days are scored with the v2.1 frozen fit, after the holdout"
        )
    kb = open_sqlite_kb(settings)
    try:
        context = context_of(kb, seed_dir)
        sets = replace(context.sets, holdout=holdout_candidates(stored))
        inputs = forward_inputs(kb, replace(context, sets=sets))
        past = sorted(inputs.past, key=lambda c: c[2])
        days = pilot_candidates(past) if chosen is PILOT else gauge_candidates(past)
        return score_offline(report_dir, chosen, judged_inputs(inputs, forward), days)
    finally:
        kb.close()
