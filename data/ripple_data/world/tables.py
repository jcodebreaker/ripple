import hashlib
from datetime import date
from pathlib import Path

from pydantic import Field, model_validator

from ripple_contracts.world import (
    MARKET_SYMBOL,
    Catalogue,
    ChannelMove,
    ChannelPrior,
    EntityRecord,
    EventLibrary,
    Sensitivity,
    WorldModel,
    latest_date,
    sorted_unique,
)
from ripple_contracts.world.base import Name, Sha256, require
from ripple_data.errors import DataError
from ripple_data.world.files import write_atomic
from ripple_data.world.moves import channel_moves, channel_priors, preferred_priors
from ripple_data.world.panel import WorldPanel, WorldPrices
from ripple_data.world.records import entity_records
from ripple_data.world.sensitivity import sensitivities


class NoMarketPricesError(DataError):
    pass


class WorldTables(WorldModel):
    as_of: date
    last_session: date
    catalogue_version: Name
    library_version: Name
    library_sha256: Sha256
    channel_moves: list[ChannelMove]
    channel_priors: list[ChannelPrior]
    sensitivities: list[Sensitivity]
    records: list[EntityRecord]
    without_prices: list[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "WorldTables":
        moves = [(m.event_id, m.channel.value) for m in self.channel_moves]
        require(sorted_unique(moves), "channel moves sorted by event then channel")
        priors = [(p.channel.value, p.symbol) for p in self.channel_priors]
        require(sorted_unique(priors), "channel priors sorted by channel then symbol")
        require(sorted_unique([s.target_id for s in self.sensitivities]), "sensitivities sorted")
        require(sorted_unique([r.target_id for r in self.records]), "records sorted")
        require(sorted_unique(self.without_prices), "without_prices sorted")
        latest = latest_date(self)
        require(latest is None or latest <= self.as_of, "no date may fall after the as-of day")
        return self

    def preferred_priors(self) -> list[ChannelPrior]:
        return [p for _, p in sorted(preferred_priors(self.channel_priors).items())]


def library_sha256(library: EventLibrary) -> str:
    return hashlib.sha256(library.model_dump_json().encode("utf-8")).hexdigest()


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
