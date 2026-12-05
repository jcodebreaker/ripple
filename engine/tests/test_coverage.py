import numpy as np
import pytest

from ripple_contracts.enums import SlotStatus
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import ANALOGUES, MAGNITUDE, ShockSlot, parse_slot_ref
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.sensitivity.coverage import (
    OPEN_CONFIDENCE,
    OPEN_VOI,
    coverage,
    coverage_seed,
    passes,
    shock_fixed,
    slot_voi,
    with_voi,
)
from ripple_testing.engine import few_events, point, set_slot

GAP_VOI = 0.05


def test_coverage_sets_voi_and_opens_uncertain_slots(any_spec: ScenarioSpec) -> None:
    slots = coverage(any_spec, LEGACY)
    assert [s.slot_id for s in slots] == [s.slot_id for s in any_spec.slots]
    for slot, old in zip(slots, any_spec.slots, strict=True):
        assert slot.voi is not None
        assert 0.0 <= slot.voi <= 1.0
        opened = slot.voi >= OPEN_VOI and slot.confidence < OPEN_CONFIDENCE
        assert slot.status == (SlotStatus.OPEN if opened else old.status)
        if old.confidence >= OPEN_CONFIDENCE:
            assert slot.status == old.status


def test_edge_slots_can_open(any_spec: ScenarioSpec) -> None:
    edges = [s for s in coverage(any_spec, LEGACY) if s.slot_id.startswith("edge:")]
    assert any(s.status == SlotStatus.OPEN for s in edges)
    assert any(s.voi is not None and s.voi >= GAP_VOI for s in edges)


def test_analogues_lead_the_shock_family(any_spec: ScenarioSpec) -> None:
    shock = {
        s.slot_id: s.voi
        for s in coverage(any_spec, LEGACY)
        if isinstance(parse_slot_ref(s.slot_id), ShockSlot)
    }
    assert max(shock, key=lambda k: shock[k] or 0.0) == str(ANALOGUES)


def test_point_slots_and_deterministic_runs(cut_spec: ScenarioSpec) -> None:
    values = slot_voi(compile_model(cut_spec, LEGACY))
    assert values[str(MAGNITUDE)] == 0.0
    assert values == slot_voi(compile_model(cut_spec, LEGACY))
    assert coverage_seed(cut_spec) != coverage_seed(cut_spec.model_copy(update={"input_hash": "x"}))


@pytest.mark.parametrize("enough", [True, False])
def test_reference_pass_fixes_the_shock(key_spec: ScenarioSpec, enough: bool) -> None:
    spec = key_spec if enough else few_events(key_spec, 2)
    model = compile_model(spec, LEGACY)
    found = passes(model, 200)
    fixed = shock_fixed(model, found.draws)
    for key, t in model.reaction.windows.items():
        expected = -t.scale if t.fallback else t.mu
        assert t.fallback is not enough
        assert np.all(fixed.z[key] == expected)
    assert np.ptp(fixed.priced_in) == 0.0
    assert np.all(found.exposed != model.layout.hub)
    assert np.any(found.exposed_spread > 0.0)


def test_with_voi_keeps_status_of_confident_slots(cut_spec: ScenarioSpec) -> None:
    slot = cut_spec.slots[0].model_copy(update={"confidence": 0.9})
    assert with_voi(slot, 0.5).status == slot.status
    assert with_voi(slot.model_copy(update={"confidence": 0.1}), 0.01).status == slot.status


def test_a_zero_shock_scores_zero(cut_spec: ScenarioSpec) -> None:
    quiet = set_slot(cut_spec, MAGNITUDE, point(0.0))
    assert set(slot_voi(compile_model(quiet, LEGACY)).values()) == {0.0}
