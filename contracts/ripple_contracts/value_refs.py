import re
from dataclasses import dataclass
from typing import Literal, get_args

from ripple_contracts.refs import (
    EdgeSlot,
    PolicySlot,
    ShockSlot,
    SlotRef,
    ThemeSlot,
    is_name,
    parse_slot_ref,
    require,
)

type EffectQuantile = Literal["p05", "p10", "p25", "p50", "p75", "p90", "p95"]
type TotalQuantile = Literal["p05", "p10", "p50", "p90", "p95"]
type ScenarioField = Literal["p", "hub"]
type GridIndex = int | Literal["final"]

FINAL: Literal["final"] = "final"
EFFECT_QUANTILES: tuple[EffectQuantile, ...] = get_args(EffectQuantile.__value__)
TOTAL_QUANTILES: tuple[TotalQuantile, ...] = get_args(TotalQuantile.__value__)
QUANTILE_PROBABILITY: dict[EffectQuantile, float] = {
    "p05": 0.05,
    "p10": 0.10,
    "p25": 0.25,
    "p50": 0.50,
    "p75": 0.75,
    "p90": 0.90,
    "p95": 0.95,
}
SCENARIO_FIELDS: tuple[ScenarioField, ...] = get_args(ScenarioField.__value__)
INDEX = re.compile(r"0|[1-9][0-9]*")


def _is_index(index: object) -> bool:
    return isinstance(index, int) and not isinstance(index, bool) and index >= 0


def _is_grid(index: object) -> bool:
    return index == FINAL or _is_index(index)


@dataclass(frozen=True)
class EffectValue:
    entity_id: str
    quantile: EffectQuantile
    index: GridIndex

    def __post_init__(self) -> None:
        ok = self.quantile in EFFECT_QUANTILES and _is_grid(self.index)
        require(is_name(self.entity_id) and ok, "effect value")

    def __str__(self) -> str:
        return f"n:{self.entity_id}:e:{self.quantile}:{self.index}"


@dataclass(frozen=True)
class TotalValue:
    entity_id: str
    quantile: TotalQuantile
    index: GridIndex

    def __post_init__(self) -> None:
        ok = self.quantile in TOTAL_QUANTILES and _is_grid(self.index)
        require(is_name(self.entity_id) and ok, "total value")

    def __str__(self) -> str:
        return f"n:{self.entity_id}:t:{self.quantile}:{self.index}"


@dataclass(frozen=True)
class BaselineValue:
    entity_id: str
    index: GridIndex

    def __post_init__(self) -> None:
        require(is_name(self.entity_id) and _is_grid(self.index), "baseline value")

    def __str__(self) -> str:
        return f"n:{self.entity_id}:b:{self.index}"


@dataclass(frozen=True)
class DriverValue:
    entity_id: str
    index: int

    def __post_init__(self) -> None:
        require(is_name(self.entity_id) and _is_index(self.index), "driver value")

    def __str__(self) -> str:
        return f"n:{self.entity_id}:d:{self.index}"


@dataclass(frozen=True)
class McapValue:
    entity_id: str

    def __post_init__(self) -> None:
        require(is_name(self.entity_id), "market value")

    def __str__(self) -> str:
        return f"n:{self.entity_id}:mcap"


@dataclass(frozen=True)
class SlotValue:
    slot: SlotRef

    def __post_init__(self) -> None:
        require(isinstance(self.slot, ShockSlot | EdgeSlot | PolicySlot | ThemeSlot), "slot value")

    def __str__(self) -> str:
        return f"s:{self.slot}"


@dataclass(frozen=True)
class ShareValue:
    player_id: str
    action_id: str

    def __post_init__(self) -> None:
        require(is_name(self.player_id) and is_name(self.action_id), "share value")

    def __str__(self) -> str:
        return f"p:{self.player_id}:{self.action_id}"


@dataclass(frozen=True)
class ScenarioValue:
    scenario_id: str
    field: ScenarioField

    def __post_init__(self) -> None:
        ok = self.field in SCENARIO_FIELDS
        require(is_name(self.scenario_id) and ok, "scenario value")

    def __str__(self) -> str:
        return f"sc:{self.scenario_id}:{self.field}"


type NodeValue = EffectValue | TotalValue | BaselineValue | DriverValue | McapValue
type ValueRef = NodeValue | SlotValue | ShareValue | ScenarioValue


def _index(text: str) -> int | None:
    return int(text) if INDEX.fullmatch(text) else None


def _grid(text: str) -> GridIndex | None:
    return FINAL if text == FINAL else _index(text)


def _node_value(entity_id: str, parts: list[str]) -> NodeValue | None:
    match parts:
        case ["e", "p05" | "p10" | "p25" | "p50" | "p75" | "p90" | "p95" as q, index]:
            grid = _grid(index)
            return None if grid is None else EffectValue(entity_id, q, grid)
        case ["t", "p05" | "p10" | "p50" | "p90" | "p95" as q, index]:
            grid = _grid(index)
            return None if grid is None else TotalValue(entity_id, q, grid)
        case ["b", index]:
            grid = _grid(index)
            return None if grid is None else BaselineValue(entity_id, grid)
        case ["d", index]:
            found = _index(index)
            return None if found is None else DriverValue(entity_id, found)
        case ["mcap"]:
            return McapValue(entity_id)
    return None


def parse_value_ref(text: str) -> ValueRef | None:
    head, _, rest = text.partition(":")
    parts = rest.split(":")
    if head != "s" and not all(is_name(p) for p in parts):
        return None
    match head, parts:
        case "n", [entity_id, *more]:
            return _node_value(entity_id, more)
        case "s", _:
            slot = parse_slot_ref(rest)
            return None if slot is None else SlotValue(slot)
        case "p", [player_id, action_id]:
            return ShareValue(player_id, action_id)
        case "sc", [scenario_id, "p" | "hub" as field]:
            return ScenarioValue(scenario_id, field)
    return None
