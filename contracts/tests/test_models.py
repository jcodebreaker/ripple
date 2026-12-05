from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from ripple_contracts.enums import EdgeType, ExposureBasis, ResearchMode, Stage
from ripple_contracts.models import (
    CONTRACT_VERSION,
    Band,
    Budget,
    Driver,
    Edge,
    QuantileSeries,
    RunEvent,
    RunStarted,
    SimSnapshot,
    Snapshot,
)
from ripple_contracts.value_refs import EFFECT_QUANTILES, QUANTILE_PROBABILITY, TOTAL_QUANTILES
from ripple_testing.engine import edge

EXAMPLE = Path(__file__).parent / "fixtures" / "snapshot_example.json"


@pytest.fixture
def example() -> Snapshot:
    return Snapshot.model_validate_json(EXAMPLE.read_text("utf-8"))


def test_spec_example_validates_as_snapshot(example: Snapshot) -> None:
    assert example.snapshot_id == "run_3f9a1c0b7d2e:v2"
    assert example.stage == Stage.FINAL
    assert example.contract_version == CONTRACT_VERSION
    assert [n.entity_id for n in example.nodes] == ["nvda", "tsmc"]
    assert example.created_at.tzinfo is not None


def test_snapshot_round_trips_through_json(example: Snapshot) -> None:
    assert Snapshot.model_validate_json(example.model_dump_json()) == example


def test_models_are_frozen(example: Snapshot) -> None:
    with pytest.raises(ValidationError):
        example.__setattr__("version", 3)


def test_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Driver.model_validate({"slot_id": None, "label": "x", "share": 0.5, "extra": 1})


def test_edge_id_must_name_its_ends() -> None:
    found = edge("nvda", "tsmc", EdgeType.SUPPLIER, 0.2, ExposureBasis.DISCLOSED)
    assert str(found.ref) == found.edge_id == "nvda>tsmc:supplier"
    wrong = {**found.model_dump(), "edge_id": "nvda>tsmc:customer"}
    with pytest.raises(ValidationError, match="does not match"):
        Edge.model_validate(wrong)


def test_fractions_are_bounded() -> None:
    with pytest.raises(ValidationError):
        Driver(slot_id=None, label="x", share=1.5)


def test_model_copy_changes_a_field(example: Snapshot) -> None:
    changed = example.model_copy(update={"version": 3})
    assert changed.version == 3
    assert example.version == 2


def test_run_event_uses_the_type_discriminator(example: Snapshot) -> None:
    budget = Budget(
        cost_cap_usd=5.0,
        max_agents=4,
        max_searches_per_agent=8,
        round_deadline_s=60.0,
        max_rounds=2,
    )
    started = RunStarted(question="q", mode=ResearchMode.OFFLINE, parent_run_id=None, budget=budget)
    ts = datetime(2026, 12, 4, tzinfo=UTC)
    for payload in (started, SimSnapshot(snapshot=example)):
        event = RunEvent(run_id=example.run_id, seq=1, ts=ts, event=payload)
        parsed = RunEvent.model_validate_json(event.model_dump_json())
        assert type(parsed.event) is type(payload)
        assert parsed == event


def test_run_event_rejects_unknown_type() -> None:
    raw = '{"run_id":"r","seq":1,"ts":"2026-12-04T00:00:00Z","event":{"type":"nope"}}'
    with pytest.raises(ValidationError):
        RunEvent.model_validate_json(raw)


def test_quantile_columns_match_the_value_grammar() -> None:
    assert tuple(QuantileSeries.model_fields) == EFFECT_QUANTILES
    assert tuple(Band.model_fields) == TOTAL_QUANTILES
    assert tuple(QUANTILE_PROBABILITY) == EFFECT_QUANTILES
