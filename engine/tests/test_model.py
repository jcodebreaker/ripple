import pytest

from ripple_contracts.dists import Point, PointParams
from ripple_contracts.enums import DistKind
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.priors import POOLED_PHI
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model


def test_compile_reads_slots_and_params(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    assert len(model.exposure) == len(model.layout.edges)
    assert sum(s is not None for s in model.sign) == 3
    assert model.params.reaction.phi.name == "phi_theme:nvda"
    assert model.params.reaction.m_ref.dist == Point(
        kind=DistKind.POINT, params=PointParams(value=0.2)
    )
    assert model.magnitude == Point(kind=DistKind.POINT, params=PointParams(value=0.0))
    assert model.player is not None


def test_invalid_specs_are_rejected(invalid_spec: tuple[ScenarioSpec, str]) -> None:
    spec, problem = invalid_spec
    with pytest.raises(InvalidSpecError, match=problem):
        compile_model(spec, LEGACY)


def test_missing_magnitude_slot_uses_the_stated_size(cut_spec: ScenarioSpec) -> None:
    trimmed = cut_spec.model_copy(
        update={"slots": [s for s in cut_spec.slots if s.slot_id != str(MAGNITUDE)]}
    )
    model = compile_model(trimmed, LEGACY)
    assert model.magnitude == Point(kind=DistKind.POINT, params=PointParams(value=0.2))
    assert model.params.reaction.phi.name == "phi_theme:msft"
    no_magnitude = trimmed.model_copy(
        update={"shock": trimmed.shock.model_copy(update={"magnitude": None})}
    )
    with pytest.raises(InvalidSpecError):
        compile_model(no_magnitude, LEGACY)


def test_pooled_phi_when_hub_has_none(key_spec: ScenarioSpec) -> None:
    params = [p for p in key_spec.params if not p.name.startswith("phi_theme:")]
    model = compile_model(key_spec.model_copy(update={"params": params}), LEGACY)
    assert model.params.reaction.phi.name == POOLED_PHI
