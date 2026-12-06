import hashlib
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Annotated

from pydantic import Field, model_validator

from ripple_contracts.hashing import canonical_text
from ripple_contracts.world import (
    FEATURES,
    Channel,
    ChannelReach,
    EventType,
    RecordRule,
    VersionKind,
    WorldModel,
    features_problem,
)
from ripple_engine.errors import InvalidSpecError

WORLD_REGISTRY_FILE = Path(__file__).parent.parent / "params" / "world_registry.json"
UNORDERED_FEATURES = frozenset({"kind", "cargo", "target", "commodity"})


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


class EventContrasts(WorldModel):
    escalation: dict[str, int]
    de_escalation: dict[str, int]
    default_reach: dict[Channel, ChannelReach]

    def check(self, event_type: EventType) -> None:
        table = set(FEATURES[event_type])
        for kind, shifts, sign in (
            ("escalation", self.escalation, 1),
            ("de_escalation", self.de_escalation, -1),
        ):
            _require(bool(shifts), f"{event_type}: {kind} shifts at least one feature")
            _require(set(shifts) <= table, f"{event_type}: {kind} shifts the event's features only")
            ordered = not set(shifts) & UNORDERED_FEATURES
            _require(ordered, f"{event_type}: {kind} never shifts a feature without an order")
            _require(all(v * sign > 0 for v in shifts.values()), f"{event_type}: {kind} direction")

    def shifts(self, kind: VersionKind) -> dict[str, int]:
        if kind is VersionKind.ESCALATION:
            return dict(self.escalation)
        if kind is VersionKind.DE_ESCALATION:
            return dict(self.de_escalation)
        return {}


class WorldRegistry(WorldModel):
    registry_version: Annotated[str, Field(pattern=r"^[a-z0-9_.-]+$")]
    record_rule: RecordRule
    prior_events: float = Field(gt=0.0, allow_inf_nan=False)
    event_types: dict[EventType, EventContrasts]

    @model_validator(mode="after")
    def _complete(self) -> "WorldRegistry":
        _require(set(self.event_types) == set(EventType), "every event type has contrasts")
        for event_type, contrasts in self.event_types.items():
            contrasts.check(event_type)
        return self

    @property
    def sha256(self) -> str:
        text = canonical_text(self.model_dump(mode="json"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def contrast_features(
        self, event_type: EventType, features: Mapping[str, str], kind: VersionKind
    ) -> dict[str, str]:
        problem = features_problem(event_type, features)
        if problem is not None:
            raise InvalidSpecError(problem)
        shifts = self.event_types[event_type].shifts(kind)
        out = {}
        for name, value in features.items():
            values = FEATURES[event_type][name].values
            at = values.index(value) + shifts.get(name, 0)
            out[name] = values[min(max(at, 0), len(values) - 1)]
        return out

    def contrast_shifts(self) -> Mapping[EventType, Mapping[VersionKind, Mapping[str, int]]]:
        kinds = (VersionKind.ESCALATION, VersionKind.DE_ESCALATION)
        return MappingProxyType(
            {
                event_type: MappingProxyType(
                    {
                        kind: MappingProxyType(self.event_types[event_type].shifts(kind))
                        for kind in kinds
                    }
                )
                for event_type in EventType
            }
        )

    def default_reach(self, event_type: EventType) -> dict[Channel, ChannelReach]:
        table = self.event_types[event_type].default_reach
        return {c: table.get(c, ChannelReach.NO) for c in sorted(Channel, key=lambda c: c.value)}


def load_world_registry(path: Path) -> WorldRegistry:
    return WorldRegistry.model_validate_json(path.read_text("utf-8"))


SHIPPED_WORLD_REGISTRY = load_world_registry(WORLD_REGISTRY_FILE)
WORLD_REGISTRY_VERSION = SHIPPED_WORLD_REGISTRY.registry_version
WORLD_REGISTRY_SHA256 = SHIPPED_WORLD_REGISTRY.sha256


def contrast_shifts() -> Mapping[EventType, Mapping[VersionKind, Mapping[str, int]]]:
    return SHIPPED_WORLD_REGISTRY.contrast_shifts()
