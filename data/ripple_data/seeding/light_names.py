from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import Field, model_validator

from ripple_contracts.models import Entity
from ripple_contracts.world import WorldModel, sorted_unique
from ripple_contracts.world.base import Label, Name, require
from ripple_data.seeding.models import SeedEvent

LIGHT_NAMES_PATH = Path("world") / "light_names.json"
GRANDFATHERED = frozenset({"HPQ", "IBM", "TXN"})

Cik = Annotated[str, Field(pattern=r"^[0-9]{10}$")]
Https = Annotated[str, Field(pattern=r"^https://[^\s]+$")]
Symbol = Annotated[str, Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9^=.\-]+$")]


class LightName(WorldModel):
    target_id: Name
    symbol: Symbol
    ticker: Symbol
    name: Label
    cik: Cik
    gics_sector: Label
    sector: Name


class LightNames(WorldModel):
    catalogue_version: Name
    roster_url: Https
    roster_fetched: date
    sec_url: Https
    sec_fetched: date
    names: list[LightName] = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> "LightNames":
        ids = [n.target_id for n in self.names]
        require(sorted_unique(ids), "light names must be sorted by target id and unique")
        symbols = [n.symbol for n in self.names]
        require(len(set(symbols)) == len(symbols), "light name symbols must be unique")
        return self

    def symbols(self) -> frozenset[str]:
        return frozenset(n.symbol for n in self.names) | frozenset(n.ticker for n in self.names)

    def ciks(self) -> frozenset[str]:
        return frozenset(n.cik for n in self.names)


def load_light_names(path: Path) -> LightNames:
    return LightNames.model_validate_json(path.read_text("utf-8"))


def company_arm_conflicts(
    entities: Sequence[Entity], events: Sequence[SeedEvent], light: LightNames
) -> list[str]:
    symbols, ciks = light.symbols() - GRANDFATHERED, light.ciks()
    found = {
        f"entity {e.entity_id}"
        for e in entities
        if e.yf_symbol in symbols
        or e.ticker in symbols
        or (e.alt_yf_symbol is not None and e.alt_yf_symbol in symbols)
        or (e.cik is not None and e.cik in ciks)
    }
    found |= {f"event {e.event_id}" for e in events if e.yf_symbol in symbols}
    return sorted(found)


def light_name_problems(
    root: Path, entities: Sequence[Entity], events: Sequence[SeedEvent]
) -> list[str]:
    path = root / LIGHT_NAMES_PATH
    if not path.is_file():
        return []
    conflicts = company_arm_conflicts(entities, events, load_light_names(path))
    return [f"light name in a company arm (v2.1, v2.2 or later): {c}" for c in conflicts]
