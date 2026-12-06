import numpy as np
import pytest

from ripple_contracts.enums import EdgeType, ShockClass, SlotStatus, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.registry import DemandChannel, Lift, SpecRegistry
from ripple_engine import create_engine
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.actions import impulses
from ripple_engine.params.registry import SHIPPED_REGISTRY, Registry
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import Primary, run
from ripple_engine.spec.build import with_hash

SIZES = (np.array([0.1]), np.array([0.05]))


def _with(spec: ScenarioSpec, rules: SpecRegistry) -> ScenarioSpec:
    return with_hash(spec.model_copy(update={"registry": rules}))


def _primary(spec: ScenarioSpec) -> tuple[Model, Primary]:
    model = compile_model(spec)
    return model, run(model, mean_draws(model)).primary


def test_legacy_covers_every_link_kind_and_shock_class() -> None:
    assert {k.id for k in SHIPPED_REGISTRY.link_kinds} == set(EdgeType)
    assert {t.id for t in SHIPPED_REGISTRY.templates} == set(ShockClass)
    assert {k.id for k in SHIPPED_REGISTRY.link_kinds if k.sign == "from_input"} == {EdgeType.RIVAL}
    empty = Registry(link_kinds=(), templates=(), hops=3)
    with pytest.raises(InvalidSpecError, match="no link kind"):
        empty.link_kind(EdgeType.RIVAL)
    with pytest.raises(InvalidSpecError, match="no template"):
        empty.template(ShockClass.KEY_PERSON_DEPARTURE)


def test_the_hash_covers_the_registry_but_not_wording(key_spec: ScenarioSpec) -> None:
    other = _with(key_spec, key_spec.registry.model_copy(update={"hops": 2}))
    assert other.input_hash != key_spec.input_hash
    assert compile_model(other).hops == 2
    player = key_spec.players[0].model_copy(update={"name": "Someone else", "who": "x"})
    slots = [
        s.model_copy(update={"label": "Reworded", "voi": 0.5, "status": SlotStatus.OPEN})
        for s in key_spec.slots
    ]
    reworded = with_hash(key_spec.model_copy(update={"players": [player], "slots": slots}))
    assert reworded.input_hash == key_spec.input_hash


def test_a_spec_whose_template_is_for_another_shock_is_refused(
    key_spec: ScenarioSpec, cut_spec: ScenarioSpec
) -> None:
    with pytest.raises(InvalidSpecError, match="template"):
        compile_model(_with(key_spec, cut_spec.registry))


def test_lift_counter_on_a_key_person_spec(key_spec: ScenarioSpec) -> None:
    rules = key_spec.registry
    assert rules.template.player is not None
    player = rules.template.player.model_copy(update={"counter": Lift()})
    template = rules.template.model_copy(update={"player": player})
    model = compile_model(_with(key_spec, rules.model_copy(update={"template": template})))
    config, layout = model.player, model.layout
    assert config is not None
    assert not config.bonus_edges.any()
    base = np.ones((1, len(layout.edges)))
    _, counter = impulses(config, layout, base, mean_draws(model).exposure, SIZES)
    assert counter[0, layout.hub] == pytest.approx(2 * 0.05)
    assert counter[0, [layout.index("amd"), layout.index("avgo")]].tolist() == [0.0, 0.0]


def test_spend_cut_without_demand_links_has_no_first_impulse(cut_spec: ScenarioSpec) -> None:
    model, legacy = _primary(cut_spec)
    rules = cut_spec.registry
    channels = tuple(c for c in rules.template.channels if not isinstance(c, DemandChannel))
    template = rules.template.model_copy(update={"channels": channels})
    _, variant = _primary(_with(cut_spec, rules.model_copy(update={"template": template})))
    assert legacy.demand[0, model.layout.index("nvda")] < 0.0
    assert not variant.demand.any()
    assert not variant.g.any()
    assert np.array_equal(variant.f1, legacy.f1)


def test_one_hop_registry_runs_end_to_end(key_spec: ScenarioSpec) -> None:
    one = _with(key_spec, key_spec.registry.model_copy(update={"hops": 1}))
    model, short = _primary(one)
    _, full = _primary(key_spec)
    asml = model.layout.index("asml")
    assert short.g[0, asml] == 0.0
    assert full.g[0, asml] != 0.0
    result = create_engine().simulate(one, Stage.V0, 200)
    assert len(result.nodes) == model.layout.n_nodes
