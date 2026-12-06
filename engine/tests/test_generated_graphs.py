import numpy as np
from engine_support import simulate_raw
from hypothesis import given, settings
from hypothesis import strategies as st

from ripple_contracts.enums import EdgeType, RoleClass, ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE, PRICED_IN
from ripple_contracts.results import SimResult
from ripple_engine import create_engine
from ripple_testing.engine import (
    Link,
    column,
    fresh_spec,
    graph_kb,
    ordered,
    point,
    set_slot,
    without_rivals,
)

GENERATED = settings(max_examples=10, deadline=None)
HUBS = {ShockClass.KEY_PERSON_DEPARTURE: "nvda", ShockClass.CUSTOMER_SPEND_CUT: "msft"}
EFFECT_ORDER = ("p05", "p10", "p25", "p50", "p75", "p90", "p95")
TOTAL_ORDER = ("p05", "p10", "p50", "p90", "p95")


@st.composite
def graphs(draw: st.DrawFn) -> ScenarioSpec:
    shock_class = draw(st.sampled_from(list(ShockClass)))
    hub = HUBS[shock_class]
    count = draw(st.integers(min_value=2, max_value=7))
    roles = draw(st.lists(st.sampled_from(list(RoleClass)), min_size=count, max_size=count))
    ids = [f"g{i}" for i in range(count)]
    links: list[Link] = []
    for i, node in enumerate(ids):
        parents = [hub, *ids[:i]]
        chosen = draw(st.lists(st.sampled_from(parents), min_size=1, max_size=2, unique=True))
        for parent in chosen:
            kind = draw(
                st.sampled_from(
                    [EdgeType.SUPPLIER, EdgeType.SUPPLIER, EdgeType.CUSTOMER, EdgeType.RIVAL]
                )
            )
            exposure = draw(st.floats(min_value=0.01, max_value=0.6))
            n_eff = draw(st.floats(min_value=1.0, max_value=60.0))
            p_exists = draw(st.floats(min_value=0.5, max_value=1.0))
            links.append((parent, node, kind, exposure, n_eff, p_exists))
    return fresh_spec(shock_class, graph_kb(hub, roles, links))


def quiet(spec: ScenarioSpec) -> ScenarioSpec:
    if spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        return set_slot(spec, MAGNITUDE, point(0.0))
    return set_slot(spec, PRICED_IN, point(1.0))


def check_result(spec: ScenarioSpec, result: SimResult) -> None:
    onsets = {n.entity.entity_id: n.onset_hours for n in spec.nodes}
    for node in result.nodes:
        assert ordered([getattr(node.effect, q) for q in EFFECT_ORDER])
        assert ordered([getattr(node.total, q) for q in TOTAL_ORDER])
        assert ordered([node.total.p05, node.effect.p50, node.total.p95])
        early = [i for i, g in enumerate(spec.grid) if g.t_hours <= onsets[node.entity_id]]
        assert all(node.effect.p05[i] == node.effect.p95[i] == 0.0 for i in early)


@GENERATED
@given(spec=graphs(), n_runs=st.integers(min_value=50, max_value=400))
def test_results_of_generated_graphs(spec: ScenarioSpec, n_runs: int) -> None:
    result = create_engine().simulate(spec, Stage.FINAL, n_runs)
    assert len(result.nodes) == len(spec.nodes)
    check_result(spec, result)
    again = create_engine().simulate(spec, Stage.FINAL, n_runs)
    assert again.model_dump_json() == result.model_dump_json()


@GENERATED
@given(spec=graphs(), seed=st.integers(min_value=1, max_value=2**40))
def test_zero_shock_on_generated_graphs(spec: ScenarioSpec, seed: int) -> None:
    assert np.any(simulate_raw(spec, 200, seed).final)
    silent = simulate_raw(quiet(spec), 200, seed)
    assert not np.any(silent.final)
    assert not np.any(silent.outcome.sec)


@GENERATED
@given(
    spec=graphs(),
    seed=st.integers(min_value=1, max_value=2**40),
    kappa=st.floats(min_value=0.05, max_value=1.5),
)
def test_sign_on_generated_graphs(spec: ScenarioSpec, seed: int, kappa: float) -> None:
    bare = without_rivals(spec, kappa)
    medians = np.median(simulate_raw(bare, 1500, seed).final, axis=0)
    suppliers = sorted({column(bare, e.dst_id) for e in bare.edges if e.type == EdgeType.SUPPLIER})
    if spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        assert np.all(medians[suppliers] <= 1e-9)
    else:
        assert np.all(medians[suppliers] * np.sign(medians[0]) >= -1e-9)


@settings(max_examples=5, deadline=None)
@given(spec=graphs())
def test_voi_on_generated_graphs(spec: ScenarioSpec) -> None:
    slots = create_engine().coverage(spec)
    assert all(s.voi is not None and 0.0 <= s.voi <= 1.0 for s in slots)
    assert all(s.voi == 0.0 for s in slots if s.dist is not None and s.dist.kind == "point")
