import json

import pytest
from pydantic import ValidationError

from ripple_contracts.world import (
    DEFAULT_RECORD_RULE,
    FEATURES,
    Channel,
    ChannelReach,
    EventType,
    VersionKind,
)
from ripple_engine import (
    SHIPPED_WORLD_REGISTRY,
    WORLD_REGISTRY_FILE,
    WORLD_REGISTRY_SHA256,
    WORLD_REGISTRY_VERSION,
    WorldRegistry,
    contrast_shifts,
)
from ripple_testing.world_fixture import CONFLICT_REACH, us_iran_event

PINNED_SHA256 = "8f05397afcfb40bbf5b15ba3a076da1d395f007e8b58f4e479903bf6cb7b637f"
UNORDERED = {"kind", "cargo", "target"}


def test_the_shipped_world_registry_is_pinned() -> None:
    assert WORLD_REGISTRY_VERSION == "world-registry-1"
    assert WORLD_REGISTRY_SHA256 == SHIPPED_WORLD_REGISTRY.sha256 == PINNED_SHA256
    assert SHIPPED_WORLD_REGISTRY.record_rule == DEFAULT_RECORD_RULE


def test_contrasts_rebuild_the_fixture_versions_and_the_conflict_reach() -> None:
    event = us_iran_event()
    for version in event.versions:
        found = SHIPPED_WORLD_REGISTRY.contrast_features(
            event.event_type, event.features, version.kind
        )
        assert found == version.features
    reach = SHIPPED_WORLD_REGISTRY.default_reach(EventType.ARMED_CONFLICT)
    assert reach == {c: CONFLICT_REACH.get(c, ChannelReach.NO) for c in reach}
    assert list(reach) == sorted(Channel, key=lambda c: c.value)


def test_contrast_shifts_are_whole_signed_steps_on_ordered_features() -> None:
    shifts = contrast_shifts()
    assert set(shifts) == set(EventType)
    for event_type, kinds in shifts.items():
        assert set(kinds) == {VersionKind.ESCALATION, VersionKind.DE_ESCALATION}
        for kind, steps in kinds.items():
            sign = 1 if kind is VersionKind.ESCALATION else -1
            assert steps
            assert set(steps) <= set(FEATURES[event_type]) - UNORDERED
            assert all(isinstance(v, int) and v * sign > 0 for v in steps.values())
    assert shifts[EventType.TARIFF][VersionKind.ESCALATION]["partners"] == 1


def test_a_registry_that_shifts_an_unordered_feature_is_refused() -> None:
    data = json.loads(WORLD_REGISTRY_FILE.read_text("utf-8"))
    data["event_types"]["chokepoint_disruption"]["escalation"]["cargo"] = 1
    with pytest.raises(ValidationError, match="without an order"):
        WorldRegistry.model_validate_json(json.dumps(data))
