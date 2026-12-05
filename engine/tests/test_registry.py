from dataclasses import replace

import numpy as np
import pytest

from ripple_contracts.enums import EdgeType, ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import EdgeSlot
from ripple_engine import create_engine
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.actions import impulses
from ripple_engine.params.registry import LEGACY, Lift, Registry, Template
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import Primary, run

SIZES = (np.array([0.1]), np.array([0.05]))


def _variant(shock_class: ShockClass, template: Template) -> Registry:
    return replace(LEGACY, templates={**LEGACY.templates, shock_class: template})


def _primary(spec: ScenarioSpec, registry: Registry) -> tuple[Model, Primary]:
    model = compile_model(spec, registry)
    return model, run(model, mean_draws(model)).primary


def test_legacy_covers_every_link_kind_and_shock_class() -> None:
    assert {k.id for k in LEGACY.link_kinds} == set(EdgeType)
    assert set(LEGACY.templates) == set(ShockClass)
    empty = Registry(link_kinds=(), templates={}, hops=3)
    with pytest.raises(InvalidSpecError, match="no link kind"):
        empty.link_kind(EdgeType.RIVAL)
    with pytest.raises(InvalidSpecError, match="no template"):
        empty.template(ShockClass.KEY_PERSON_DEPARTURE)


def test_only_signed_link_kinds_get_a_sign_slot(any_spec: ScenarioSpec) -> None:
    signed = {k.id for k in LEGACY.link_kinds if k.sign == "from_input"}
    assert signed == {EdgeType.RIVAL}
    slots = {s.slot_id for s in any_spec.slots}
    for edge in any_spec.edges:
        assert (str(EdgeSlot(edge.ref, "sign")) in slots) == (edge.type in signed)


def test_model_carries_the_registry_it_was_compiled_with(any_spec: ScenarioSpec) -> None:
    model = compile_model(any_spec, replace(LEGACY, hops=2))
    assert model.template is LEGACY.templates[any_spec.shock.shock_class]
    assert (model.link_kinds, model.hops) == (LEGACY.link_kinds, 2)


def test_lift_counter_on_a_key_person_spec(key_spec: ScenarioSpec) -> None:
    key = ShockClass.KEY_PERSON_DEPARTURE
    player = replace(LEGACY.templates[key].player, counter=Lift())
    model = compile_model(key_spec, _variant(key, replace(LEGACY.templates[key], player=player)))
    config, layout = model.player, model.layout
    assert config is not None
    assert not config.bonus_edges.any()
    base = np.ones((1, len(layout.edges)))
    _, counter = impulses(config, layout, base, mean_draws(model).exposure, SIZES)
    assert counter[0, layout.hub] == pytest.approx(2 * 0.05)
    assert counter[0, [layout.index("amd"), layout.index("avgo")]].tolist() == [0.0, 0.0]


def test_spend_cut_without_demand_links_has_no_first_impulse(cut_spec: ScenarioSpec) -> None:
    model, legacy = _primary(cut_spec, LEGACY)
    cut = ShockClass.CUSTOMER_SPEND_CUT
    template = replace(LEGACY.templates[cut], demand_through=())
    _, variant = _primary(cut_spec, _variant(cut, template))
    assert legacy.demand[0, model.layout.index("nvda")] < 0.0
    assert not variant.demand.any()
    assert not variant.g.any()
    assert np.array_equal(variant.f1, legacy.f1)


def test_one_hop_registry_runs_end_to_end(key_spec: ScenarioSpec) -> None:
    one = replace(LEGACY, hops=1)
    model, short = _primary(key_spec, one)
    _, full = _primary(key_spec, LEGACY)
    asml = model.layout.index("asml")
    assert short.g[0, asml] == 0.0
    assert full.g[0, asml] != 0.0
    result = create_engine(one).simulate(key_spec, Stage.V0, 200)
    assert len(result.nodes) == model.layout.n_nodes
