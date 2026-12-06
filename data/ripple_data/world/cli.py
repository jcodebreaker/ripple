import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

import typer

from ripple_contracts.enums import Calendar
from ripple_contracts.errors import RippleError
from ripple_contracts.settings import Settings
from ripple_contracts.world.base import NAME_PATTERN
from ripple_data.market.prices import last_complete_day
from ripple_data.seeding.files import SeedFiles
from ripple_data.sources.yfinance_source import YFinanceSource
from ripple_data.world.build import world_build
from ripple_data.world.fetch import fetch_catalogue
from ripple_data.world.files import (
    CATALOGUE_FILE,
    LIGHT_NAMES_FILE,
    SEED_DIR,
    WORLD_DIR,
    load_catalogue,
    load_library,
    write_atomic,
)


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(code=1)


def _day(text: str | None) -> date:
    if not text:
        return last_complete_day(Calendar.US, datetime.now(UTC))
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise _fail(f"--as-of must be a date as YYYY-MM-DD, got {text!r}") from error


def world_build_command(
    as_of: Annotated[
        str | None, typer.Option("--as-of", help="As-of day, YYYY-MM-DD (16:00 New York).")
    ] = None,
    offline: Annotated[bool, typer.Option(help="Use stored prices only.")] = False,
    refresh: Annotated[bool, typer.Option(help="Download prices again.")] = False,
    world_dir: Annotated[Path, typer.Option(help="Local world store folder.")] = WORLD_DIR,
) -> None:
    day = _day(as_of)
    source = None if offline else YFinanceSource()
    try:
        result = world_build(world_dir, day, load_catalogue(), load_library(), source, refresh)
    except RippleError as error:
        raise _fail(str(error)) from error
    tables = result.tables
    if result.loaded is not None:
        typer.echo(f"price bars written: {result.loaded.written}")
        for symbol in result.loaded.missing:
            typer.echo(f"no prices: {symbol}")
    typer.echo(f"last session: {tables.last_session}")
    typer.echo(f"channel moves: {len(tables.channel_moves)}")
    typer.echo(f"channel priors: {len(tables.channel_priors)}")
    typer.echo(f"sensitivities: {len(tables.sensitivities)}")
    typer.echo(f"records: {len(tables.records)}")
    typer.echo(f"tables: {result.path}")


def world_catalogue_command(
    version: Annotated[str, typer.Option("--version", help="New catalogue version name.")],
) -> None:
    if not re.fullmatch(NAME_PATTERN, version):
        raise _fail(f"--version must match {NAME_PATTERN}")
    if CATALOGUE_FILE.is_file() and load_catalogue().catalogue_version == version:
        raise _fail(f"catalogue {version} exists; seeds are append-only, choose a new version")
    today = datetime.now(UTC).date()
    try:
        catalogue, light = fetch_catalogue(
            Settings(), SeedFiles(SEED_DIR).entities(), today, version
        )
    except RippleError as error:
        raise _fail(str(error)) from error
    write_atomic(CATALOGUE_FILE, catalogue.model_dump_json(indent=1, exclude_none=True) + "\n")
    write_atomic(LIGHT_NAMES_FILE, light.model_dump_json(indent=1) + "\n")
    typer.echo(f"catalogue rows: {len(catalogue.rows)}; light names: {len(light.names)}")
