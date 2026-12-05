import pytest

from ripple_contracts.dists import Point, PointParams
from ripple_contracts.enums import DistKind
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE, PRICED_IN, PolicySlot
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
    missing = [p for p in key_spec.params if p.name != "m_ref"]
    with pytest.raises(InvalidSpecError, match="m_ref"):
        compile_model(key_spec.model_copy(update={"params": missing}), LEGACY)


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


def test_missing_priced_in_slot_is_rejected(any_spec: ScenarioSpec) -> None:
    trimmed = any_spec.model_copy(
        update={"slots": [s for s in any_spec.slots if s.slot_id != str(PRICED_IN)]}
    )
    with pytest.raises(InvalidSpecError, match="shock:priced_in"):
        compile_model(trimmed, LEGACY)


def test_player_without_policy_slot_is_rejected(any_spec: ScenarioSpec) -> None:
    slot_id = str(PolicySlot(any_spec.players[0].player_id))
    without = any_spec.model_copy(
        update={"slots": [s for s in any_spec.slots if s.slot_id != slot_id]}
    )
    with pytest.raises(InvalidSpecError, match="no policy slot"):
        compile_model(without, LEGACY)
    emptied = [
        s.model_copy(update={"policy": None}) if s.slot_id == slot_id else s for s in any_spec.slots
    ]
    with pytest.raises(InvalidSpecError, match="no policy slot"):
        compile_model(any_spec.model_copy(update={"slots": emptied}), LEGACY)


@pytest.mark.parametrize(
    ("members", "problem"),
    [
        ([], "no members"),
        (["meta", "meta"], "duplicate members"),
        (["nvda"], "the shocked company"),
        (["googl"], "outside the spec: googl"),
    ],
)
def test_bad_player_members_are_rejected(
    key_spec: ScenarioSpec, members: list[str], problem: str
) -> None:
    player = key_spec.players[0].model_copy(update={"member_ids": members})
    with pytest.raises(InvalidSpecError, match=problem):
        compile_model(key_spec.model_copy(update={"players": [player]}), LEGACY)


def test_pooled_phi_when_hub_has_none(key_spec: ScenarioSpec) -> None:
    params = [p for p in key_spec.params if not p.name.startswith("phi_theme:")]
    model = compile_model(key_spec.model_copy(update={"params": params}), LEGACY)
    assert model.params.reaction.phi.name == POOLED_PHI


def test_invalid_specs_are_rejected(key_spec: ScenarioSpec) -> None:
    with pytest.raises(InvalidSpecError):
        compile_model(key_spec.model_copy(update={"grid": []}), LEGACY)
    edge_slot = f"edge:{key_spec.edges[0].edge_id}:exposure"
    with pytest.raises(InvalidSpecError):
        compile_model(
            key_spec.model_copy(
                update={"slots": [s for s in key_spec.slots if s.slot_id != edge_slot]}
            ),
            LEGACY,
        )
