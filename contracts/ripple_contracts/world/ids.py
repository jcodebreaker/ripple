from dataclasses import dataclass
from typing import Annotated

from pydantic import PlainSerializer, PlainValidator, WithJsonSchema

from ripple_contracts.refs import is_name, require
from ripple_contracts.world.vocab import WORLD_QUANTILES, Channel, Horizon, WorldQuantile

WORLD_PREFIX = "world"


def _horizon_ok(horizon: object) -> bool:
    return isinstance(horizon, Horizon)


@dataclass(frozen=True)
class WorldTargetValue:
    version_id: str
    target_id: str
    horizon: Horizon
    quantile: WorldQuantile

    def __post_init__(self) -> None:
        names = is_name(self.version_id) and is_name(self.target_id)
        ok = _horizon_ok(self.horizon) and self.quantile in WORLD_QUANTILES
        require(names and ok, "world target value")

    def __str__(self) -> str:
        return ":".join(
            (WORLD_PREFIX, self.version_id, "target", self.target_id, self.horizon, self.quantile)
        )


@dataclass(frozen=True)
class WorldChannelValue:
    version_id: str
    channel: Channel
    horizon: Horizon
    quantile: WorldQuantile

    def __post_init__(self) -> None:
        ok = isinstance(self.channel, Channel) and _horizon_ok(self.horizon)
        require(is_name(self.version_id) and ok and self.quantile in WORLD_QUANTILES, "world value")

    def __str__(self) -> str:
        return ":".join(
            (WORLD_PREFIX, self.version_id, "channel", self.channel, self.horizon, self.quantile)
        )


@dataclass(frozen=True)
class WorldRecordValue:
    version_id: str
    target_id: str
    event_id: str
    horizon: Horizon

    def __post_init__(self) -> None:
        names = is_name(self.version_id) and is_name(self.target_id) and is_name(self.event_id)
        require(names and _horizon_ok(self.horizon), "world record value")

    def __str__(self) -> str:
        return ":".join(
            (WORLD_PREFIX, self.version_id, "record", self.target_id, self.event_id, self.horizon)
        )


type WorldValueRef = WorldTargetValue | WorldChannelValue | WorldRecordValue

_HORIZONS = {h.value: h for h in Horizon}
_CHANNELS = {c.value: c for c in Channel}


def parse_world_value(text: str) -> WorldValueRef | None:
    parts = text.split(":")
    if len(parts) < 2 or parts[0] != WORLD_PREFIX or not all(is_name(p) for p in parts[1:]):
        return None
    match parts[1:]:
        case [
            version_id,
            "target",
            target_id,
            "h1" | "h5" | "h20" as h,
            "p10" | "p50" | "p90" as q,
        ]:
            return WorldTargetValue(version_id, target_id, _HORIZONS[h], q)
        case [version_id, "channel", c, "h1" | "h5" | "h20" as h, "p10" | "p50" | "p90" as q]:
            channel = _CHANNELS.get(c)
            return (
                None if channel is None else WorldChannelValue(version_id, channel, _HORIZONS[h], q)
            )
        case [version_id, "record", target_id, event_id, "h1" | "h5" | "h20" as h]:
            return WorldRecordValue(version_id, target_id, event_id, _HORIZONS[h])
    return None


def format_world_value(ref: WorldValueRef) -> str:
    return str(ref)


def _world_input(value: object) -> WorldValueRef:
    if isinstance(value, WorldTargetValue | WorldChannelValue | WorldRecordValue):
        return value
    ref = parse_world_value(value) if isinstance(value, str) else None
    if ref is None:
        raise ValueError(f"not a world value id: {value!r}")
    return ref


type WorldValueText = Annotated[
    WorldValueRef,
    PlainValidator(_world_input),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string"}),
]
