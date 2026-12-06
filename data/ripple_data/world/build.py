from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from ripple_contracts.enums import Calendar
from ripple_contracts.protocols import MarketDataSource
from ripple_contracts.world import Catalogue, EventLibrary
from ripple_data.errors import DataError
from ripple_data.market.prices import last_complete_day
from ripple_data.world.prices import (
    LoadReport,
    StorePrices,
    load_world_prices,
    open_world_store,
    world_symbols,
)
from ripple_data.world.sessions import session_on_or_before
from ripple_data.world.tables import WorldTables, build_tables, write_tables


class StaleStoreError(DataError):
    pass


@dataclass(frozen=True)
class WorldBuild:
    loaded: LoadReport | None
    tables: WorldTables
    path: Path


def expected_session(as_of: date, now: datetime) -> date:
    return session_on_or_before(min(last_complete_day(Calendar.US, now), as_of))


def world_build(
    world_dir: Path,
    as_of: date,
    catalogue: Catalogue,
    library: EventLibrary,
    source: MarketDataSource | None,
    refresh: bool = False,
    now: datetime | None = None,
) -> WorldBuild:
    moment = now or datetime.now(UTC)
    store = open_world_store(world_dir)
    try:
        loaded = None
        if source is not None:
            symbols = world_symbols(catalogue)
            loaded = load_world_prices(store, source, symbols, as_of, refresh, moment)
        tables = build_tables(StorePrices(store.market), catalogue, library, as_of)
    finally:
        store.close()
    expected = expected_session(as_of, moment)
    if tables.last_session < expected:
        raise StaleStoreError(
            f"stored prices end {tables.last_session}, the as-of needs {expected}; "
            "run world-build without --offline"
        )
    return WorldBuild(loaded=loaded, tables=tables, path=write_tables(tables, world_dir))
