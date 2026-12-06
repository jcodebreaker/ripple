from datetime import date
from pathlib import Path

from ripple_contracts.world import (
    MARKET_SYMBOL,
    Catalogue,
    EventLibrary,
    WorldTables,
    library_sha256,
    preferred_priors,
)
from ripple_data.errors import DataError
from ripple_data.world.files import write_atomic
from ripple_data.world.moves import channel_moves, channel_priors
from ripple_data.world.panel import WorldPanel, WorldPrices
from ripple_data.world.records import entity_records
from ripple_data.world.sensitivity import sensitivities


class NoMarketPricesError(DataError):
    pass


def build_tables(
    prices: WorldPrices, catalogue: Catalogue, library: EventLibrary, as_of: date
) -> WorldTables:
    panel = WorldPanel(prices, as_of)
    last = panel.last_session()
    if last is None:
        raise NoMarketPricesError(f"no {MARKET_SYMBOL} prices on or before {as_of}")
    priors = channel_priors(panel)
    return WorldTables(
        as_of=as_of,
        last_session=last,
        catalogue_version=catalogue.catalogue_version,
        library_version=library.library_version,
        library_sha256=library_sha256(library),
        channel_moves=channel_moves(panel, library),
        channel_priors=priors,
        sensitivities=sensitivities(panel, catalogue, preferred_priors(priors)),
        records=entity_records(panel, catalogue, library),
        without_prices=sorted(r.target_id for r in catalogue.rows if not panel.has(r.symbol)),
    )


def tables_path(world_dir: Path, as_of: date) -> Path:
    return world_dir / f"tables_{as_of.isoformat()}.json"


def write_tables(tables: WorldTables, world_dir: Path) -> Path:
    path = tables_path(world_dir, tables.as_of)
    write_atomic(path, tables.model_dump_json(indent=1))
    return path


def read_tables(path: Path) -> WorldTables:
    return WorldTables.model_validate_json(path.read_text("utf-8"))
