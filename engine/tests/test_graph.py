import numpy as np
import pytest

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels import pass_through
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import channel_context
from ripple_engine.spec.build import with_hash
from ripple_testing.engine import chain_kb, column, fresh_spec, point, simulate_raw


def test_edge_weights_combine_sign_kappa_exposure_and_existence(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = mean_draws(model)
    weights = pass_through.edge_weights(model.layout, draws)
    i = [e.edge_id for e in model.layout.edges].index("nvda>tsmc:supplier")
    kappa = pass_through.kappa_matrix(model.layout, draws)[0, i]
    assert weights[0, i] == kappa * 0.12**0.5 * 0.98
    rival = [e.edge_id for e in model.layout.edges].index("nvda>amd:rival")
    assert weights[0, rival] < 0.0


def test_push_and_spread_on_a_known_graph(key_spec: ScenarioSpec) -> None:
    layout = compile_model(key_spec, LEGACY).layout
    weights = np.zeros((1, len(layout.edges)))
    tsmc_asml = [e.edge_id for e in layout.edges].index("tsmc>asml:supplier")
    weights[0, tsmc_asml] = 0.5
    first = np.zeros((1, layout.n_nodes))
    first[0, layout.index("tsmc")] = 2.0
    pushed = pass_through.push(weights, first, layout)
    assert pushed[0, layout.index("asml")] == 1.0
    total = pass_through.propagate(weights, first, np.array([0.5]), layout, 3)
    assert total[0, layout.index("asml")] == 0.5
    assert total[0, layout.index("tsmc")] == 2.0


def test_hub_is_cut_out_and_demand_targets_suppliers(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec, LEGACY)
    layout = model.layout
    free = pass_through.hub_free(layout)
    assert not free[layout.from_hub()].any()
    draws = mean_draws(model)
    demand = pass_through.demand_impulse(channel_context(model, draws))
    edge = [(e.src_id, e.dst_id) for e in layout.edges].index(("msft", "nvda"))
    base = pass_through.revenue_base(draws)[0, edge]
    assert demand[0, layout.index("nvda")] == -base * draws.magnitude[0]
    assert demand[0, layout.index("tsmc")] == 0.0
    base = np.ones((1, len(layout.edges)))
    impulse = pass_through.from_hub(layout, base, np.array([2.0]))
    assert impulse[0, layout.index("amd")] == 2.0


def test_third_hop_is_weighted_by_delta_squared(key_spec: ScenarioSpec) -> None:
    layout = compile_model(key_spec, LEGACY).layout
    ids = [(e.src_id, e.dst_id) for e in layout.edges]
    weights = np.zeros((1, len(layout.edges)))
    for pair, weight in ((("meta", "nvda"), 0.5), (("nvda", "tsmc"), 0.4), (("tsmc", "asml"), 0.5)):
        weights[0, ids.index(pair)] = weight
    first = np.zeros((1, layout.n_nodes))
    first[0, layout.index("meta")] = 1.0
    total = pass_through.propagate(weights, first, np.array([0.5]), layout, 3)
    expected = {"meta": 1.0, "nvda": 0.5 * 0.5, "tsmc": 0.5**2 * 0.5 * 0.4, "asml": 0.0}
    for entity_id, value in expected.items():
        assert total[0, layout.index(entity_id)] == pytest.approx(value)


def test_hop_loop_matches_the_closed_forms_bit_for_bit(key_spec: ScenarioSpec) -> None:
    layout = compile_model(key_spec, LEGACY).layout
    rng = np.random.default_rng(7)
    weights = rng.normal(size=(4, len(layout.edges)))
    first = rng.normal(size=(4, layout.n_nodes))
    d = rng.uniform(0.1, 0.9, size=4)
    second = pass_through.push(weights, first, layout)
    third = pass_through.push(weights, second, layout)
    fourth = pass_through.push(weights, third, layout)
    step = d[:, None]
    closed = {
        1: first,
        2: first + step * second,
        3: first + step * second + step * step * third,
        4: first + step * second + step * step * third + step * step * step * fourth,
    }
    for hops, expected in closed.items():
        assert np.array_equal(pass_through.propagate(weights, first, d, layout, hops), expected)
    with pytest.raises(InvalidSpecError, match="at least one hop"):
        pass_through.propagate(weights, first, d, layout, 0)


@pytest.mark.parametrize(
    ("shock_class", "hub"),
    [(ShockClass.KEY_PERSON_DEPARTURE, "nvda"), (ShockClass.CUSTOMER_SPEND_CUT, "msft")],
)
def test_hop_decay_holds_on_a_strong_chain(shock_class: ShockClass, hub: str) -> None:
    spec = fresh_spec(shock_class, chain_kb((0.9, 0.9), hub))
    strong = point(1.5)
    params = [
        p.model_copy(update={"dist": strong}) if p.name == "kappa_supplier" else p
        for p in spec.params
    ]
    spec = with_hash(spec.model_copy(update={"params": params}))
    medians = np.abs(np.median(simulate_raw(spec, 2000, 3).final, axis=0))
    assert medians[column(spec, "b")] < 0.9 * medians[column(spec, "a")]
