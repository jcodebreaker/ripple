import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Annotated

import typer

from ripple_contracts.errors import RippleError
from ripple_contracts.world import WorldSpec
from ripple_data.world.files import REPO_ROOT, WORLD_DIR, load_catalogue, load_library, write_atomic
from ripple_data.world.prices import StorePrices, open_world_store
from ripple_data.worldreplay.assembler import Assembler
from ripple_data.worldreplay.drift import drift, load_frozen_report
from ripple_data.worldreplay.freeze import (
    REGISTRATION_FILE,
    file_sha1,
    freeze_registration,
    load_registration,
)
from ripple_data.worldreplay.inputs import ReplayInputs
from ripple_data.worldreplay.report import REPORT_STEM, run_replay, write_report
from ripple_engine import assemble_world

REPORT_DIR = REPO_ROOT / "data" / "reports"
NOT_WIRED = "no world assembler is wired"
REPLAY_RUN_ID = "world-replay"
REPLAY_PIPELINE_VERSION = "world-replay-7.5-r1"


def assemble_replay(inputs: ReplayInputs) -> Sequence[WorldSpec]:
    return assemble_world(
        inputs.event,
        inputs.catalogue,
        inputs.library,
        inputs.tables,
        run_id=REPLAY_RUN_ID,
        created_at=datetime.combine(inputs.as_of, time(), UTC),
        pipeline_version=REPLAY_PIPELINE_VERSION,
        exclude_event=inputs.exclude_event,
        strictly_before=inputs.strictly_before,
    ).specs


def default_assembler() -> Assembler | None:
    return assemble_replay


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(code=1)


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise _fail(f"--as-of must be a date as YYYY-MM-DD, got {text!r}") from error


def world_replay_command(
    as_of: Annotated[str, typer.Option("--as-of", help="As-of day, YYYY-MM-DD.")],
    out: Annotated[Path, typer.Option("--out", help="Folder the report is written to.")],
    registration: Annotated[
        Path, typer.Option(help="The frozen 7.5 R-1 registration file.")
    ] = REPORT_DIR / REGISTRATION_FILE,
    world_dir: Annotated[Path, typer.Option(help="Local world store folder.")] = WORLD_DIR,
    against: Annotated[
        Path | None, typer.Option(help="A frozen replay report to check drift against.")
    ] = None,
    against_sha1: Annotated[
        str | None, typer.Option(help="The pinned sha1 of the frozen report.")
    ] = None,
) -> None:
    day = _day(as_of)
    assembler = default_assembler()
    if assembler is None:
        raise _fail(NOT_WIRED)
    if (against is None) != (against_sha1 is None):
        raise _fail("--against and --against-sha1 go together")
    catalogue, library = load_catalogue(), load_library()
    store = open_world_store(world_dir)
    try:
        frozen = load_registration(registration, catalogue, library)
        base = load_frozen_report(against, against_sha1) if against and against_sha1 else None
        report = run_replay(StorePrices(store.market), catalogue, library, day, assembler, frozen)
        found = drift(base, report) if base is not None else None
    except RippleError as error:
        raise _fail(str(error)) from error
    finally:
        store.close()
    drift_path = out / f"{REPORT_STEM}_drift_{day.isoformat()}.json"
    try:
        paths = write_report(report, out)
        if found is not None:
            write_atomic(drift_path, json.dumps(found, indent=1, sort_keys=True) + "\n")
    except OSError as error:
        raise _fail(f"could not write to {out}: {error}") from error
    typer.echo(f"report: {paths.json} (sha1 {file_sha1(paths.json)})")
    typer.echo(f"summary: {paths.markdown}")
    if found is not None:
        typer.echo(f"drift: {found['status']} ({drift_path})")


def world_replay_freeze_command(
    report_dir: Annotated[Path, typer.Option(help="Folder for the registration.")] = REPORT_DIR,
    i_have_owner_approval: Annotated[
        bool, typer.Option("--i-have-owner-approval", help="The owner has said go.")
    ] = False,
) -> None:
    try:
        path = freeze_registration(
            report_dir,
            load_catalogue(),
            load_library(),
            datetime.now(UTC),
            owner_approved=i_have_owner_approval,
        )
    except RippleError as error:
        raise _fail(str(error)) from error
    typer.echo(f"7.5 R-1 registered: {path} (sha1 {file_sha1(path)}); pin the sha1 in DECISIONS")
