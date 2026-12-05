import itertools

import numpy as np
import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from ripple_contracts.enums import DistKind, EdgeType, ShockClass, Stage
from ripple_contracts.models import Dist, Edge, ScenarioSpec, Snapshot
from ripple_engine import create_engine
from ripple_engine.coverage import SHOCK_FAMILY, coverage
from ripple_engine.ids import MAGNITUDE, PRICED_IN, exists_slot, exposure_slot, policy_slot
from ripple_engine.players import ACTION_IDS
from ripple_engine.sampling import simulation_seed
from ripple_engine.simulation import Outcome
from ripple_engine.spec_builder import with_hash
from ripple_engine.testing import (
    beta,
    chain_kb,
    column,
    edge_component,
    fresh_spec,
    ordered,
    point,
    relative_spread,
    set_slot,
    simulate_raw,
    without_rivals,
)
from ripple_engine.timing import arrival, half_width_80

PROPERTY = settings(
    max_examples=8, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
SEEDS = st.integers(min_value=1, max_value=2**40)
EFFECT_ORDER = ("p05", "p10", "p25", "p50", "p75", "p90", "p95")
TOTAL_ORDER = ("p05", "p10", "p50", "p90", "p95")
TOLERANCE = 0.02


@PROPERTY
@given(n_runs=st.integers(min_value=40, max_value=400), stage=st.sampled_from(list(Stage)))
def test_quantile_ordering(any_spec: ScenarioSpec, n_runs: int, stage: Stage) -> None:
    snapshot = create_engine().simulate(any_spec, stage, 1, n_runs)
    for node in snapshot.nodes:
        assert ordered([getattr(node.effect, q) for q in EFFECT_ORDER])
        assert ordered([getattr(node.total, q) for q in TOTAL_ORDER])
        assert ordered([node.total.p05, node.effect.p50, node.total.p95])


@PROPERTY
@given(
    n_runs=st.integers(min_value=10, max_value=200),
    stage=st.sampled_from(list(Stage)),
    mean=st.floats(min_value=0.06, max_value=0.9),
)
def test_determinism(any_spec: ScenarioSpec, n_runs: int, stage: Stage, mean: float) -> None:
    first = create_engine().simulate(any_spec, stage, 2, n_runs)
    second = create_engine().simulate(any_spec, stage, 2, n_runs)
    assert first.model_dump_json() == second.model_dump_json()
    other_stage = next(s for s in Stage if s != stage)
    moved = create_engine().simulate(any_spec, other_stage, 2, n_runs)
    assert moved.seed != first.seed
    assert [n.effect.p50 for n in moved.nodes] != [n.effect.p50 for n in first.nodes]
    changed = set_slot(any_spec, PRICED_IN, beta(mean, 10.0))
    assert changed.input_hash != any_spec.input_hash
    assert simulation_seed(changed, stage, n_runs) != simulation_seed(any_spec, stage, n_runs)


def loosened(spec: ScenarioSpec, edge: Edge, factor: float, p_exists: float) -> list[ScenarioSpec]:
    exposure = beta(edge.exposure_mean, edge.exposure_n_eff * factor)
    exists = Dist(kind=DistKind.BERNOULLI, params={"p": p_exists})
    return [
        set_slot(spec, exposure_slot(edge.edge_id), exposure),
        set_slot(spec, exists_slot(edge.edge_id), exists),
    ]


@PROPERTY
@given(seed=SEEDS, data=st.data())
def test_uncertainty_monotonicity(any_spec: ScenarioSpec, seed: int, data: st.DataObject) -> None:
    edge = data.draw(st.sampled_from(any_spec.edges))
    spread = relative_spread(edge_component(any_spec, edge.edge_id, edge.dst_id, 3000, seed))
    assume(spread is not None)
    assert spread is not None
    lower = data.draw(st.floats(min_value=0.05, max_value=0.9))
    higher = data.draw(st.floats(min_value=1.2, max_value=10.0))
    p_low = data.draw(st.floats(min_value=0.5, max_value=edge.p_exists - 0.01))
    p_high = data.draw(st.floats(min_value=edge.p_exists, max_value=1.0))
    cases = [(s, 1.0) for s in loosened(any_spec, edge, lower, p_low)]
    cases += [(s, -1.0) for s in loosened(any_spec, edge, higher, p_high)]
    for spec, direction in cases:
        found = relative_spread(edge_component(spec, edge.edge_id, edge.dst_id, 3000, seed))
        if found is not None:
            assert direction * (found - spread) / spread >= -TOLERANCE


@PROPERTY
@given(seed=SEEDS, data=st.data(), confidence=st.floats(min_value=0.0, max_value=1.0))
def test_confidence_is_only_a_label(
    any_spec: ScenarioSpec, seed: int, data: st.DataObject, confidence: float
) -> None:
    slot = data.draw(st.sampled_from([s for s in any_spec.slots if s.dist is not None]))
    surer = set_slot(any_spec, slot.slot_id, slot.dist, confidence=max(confidence, slot.confidence))
    before, after = simulate_raw(any_spec, 300, seed), simulate_raw(surer, 300, seed)
    assert np.array_equal(before.final, after.final)
    assert np.array_equal(before.outcome.action, after.outcome.action)
    old = {
        n.entity_id: n.confidence for n in create_engine().simulate(any_spec, Stage.V0, 0, 50).nodes
    }
    new = create_engine().simulate(surer, Stage.V0, 0, 50).nodes
    assert all(n.confidence >= old[n.entity_id] for n in new)


@PROPERTY
@given(seed=SEEDS)
def test_zero_shock(key_spec: ScenarioSpec, cut_spec: ScenarioSpec, seed: int) -> None:
    quiet_cut = set_slot(cut_spec, MAGNITUDE, point(0.0))
    quiet_key = set_slot(key_spec, PRICED_IN, point(1.0))
    for loud, quiet in ((cut_spec, quiet_cut), (key_spec, quiet_key)):
        assert np.any(simulate_raw(loud, 300, seed).final)
        simulated = simulate_raw(quiet, 300, seed)
        assert not np.any(simulated.final)
        assert not np.any(simulated.outcome.sec)
        assert not np.any(simulated.outcome.primary.r1)
        assert not np.any(simulated.outcome.primary.drift)
    snapshot = create_engine().simulate(quiet_cut, Stage.V0, 0, 200)
    assert all(not any(n.effect.p05 + n.effect.p95) for n in snapshot.nodes)
    assert all(
        s.share == (1.0 if s.action_id == "hold" else 0.0) for s in snapshot.players[0].histogram
    )


@PROPERTY
@given(seed=SEEDS, kappa=st.floats(min_value=0.05, max_value=1.5))
def test_sign(key_spec: ScenarioSpec, cut_spec: ScenarioSpec, seed: int, kappa: float) -> None:
    for spec in (key_spec, cut_spec):
        bare = without_rivals(spec, kappa)
        medians = np.median(simulate_raw(bare, 2000, seed).final, axis=0)
        suppliers = sorted(
            {column(bare, e.dst_id) for e in bare.edges if e.type == EdgeType.SUPPLIER}
        )
        if spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT:
            assert np.all(medians[suppliers] <= 1e-9)
        else:
            assert np.all(medians[suppliers] * np.sign(medians[0]) >= -1e-9)


@PROPERTY
@given(seed=SEEDS, data=st.data())
def test_monotone_exposure(any_spec: ScenarioSpec, seed: int, data: st.DataObject) -> None:
    hub = any_spec.shock.target_id
    edge = data.draw(
        st.sampled_from(
            [e for e in any_spec.edges if e.type == EdgeType.SUPPLIER and e.src_id == hub]
        )
    )
    dst = column(any_spec, edge.dst_id)
    raised = data.draw(st.floats(min_value=edge.exposure_mean, max_value=0.95))
    bigger = set_slot(any_spec, exposure_slot(edge.edge_id), beta(raised, edge.exposure_n_eff))
    before = abs(float(np.median(simulate_raw(any_spec, 2000, seed).final[:, dst])))
    after = abs(float(np.median(simulate_raw(bigger, 2000, seed).final[:, dst])))
    assert after >= before - 0.02


@PROPERTY
@given(
    seed=SEEDS,
    exposures=st.tuples(
        st.floats(min_value=0.02, max_value=0.4), st.floats(min_value=0.02, max_value=0.4)
    ),
)
def test_hop_decay(seed: int, exposures: tuple[float, float]) -> None:
    cases = (
        (ShockClass.KEY_PERSON_DEPARTURE, "nvda", 0),
        (ShockClass.CUSTOMER_SPEND_CUT, "msft", 1),
    )
    for shock_class, hub, start in cases:
        spec = fresh_spec(shock_class, chain_kb(exposures, hub))
        medians = np.abs(np.median(simulate_raw(spec, 2000, seed).final, axis=0))
        chain = [medians[column(spec, k)] for k in (hub, "a", "b")][start:]
        assert all(later <= earlier + 1e-9 for earlier, later in itertools.pairwise(chain))


@PROPERTY
@given(
    onset=st.floats(min_value=0.0, max_value=200.0),
    tau=st.floats(min_value=0.1, max_value=200.0),
    shape=st.floats(min_value=0.3, max_value=3.0),
    times=st.lists(st.floats(min_value=0.0, max_value=720.0), min_size=2, max_size=30),
)
def test_timing_curve(onset: float, tau: float, shape: float, times: list[float]) -> None:
    t = np.array(sorted(times))
    curve = arrival(t, np.array([onset]), np.array([[tau]]), np.array([[shape]]))[0, 0]
    assert np.all(curve[t <= onset] == 0.0)
    assert np.all(np.diff(curve) >= 0.0)
    assert np.all((curve >= 0.0) & (curve <= 1.0))


@pytest.mark.parametrize("fixture", ["key_snapshot", "cut_snapshot"])
def test_effect_is_zero_before_onset(fixture: str, request: pytest.FixtureRequest) -> None:
    snapshot: Snapshot = request.getfixturevalue(fixture)
    spec = request.getfixturevalue("key_spec" if fixture == "key_snapshot" else "cut_spec")
    onsets = {n.entity.entity_id: n.onset_hours for n in spec.nodes}
    for node in snapshot.nodes:
        early = [i for i, g in enumerate(spec.grid) if g.t_hours <= onsets[node.entity_id]]
        for q in EFFECT_ORDER:
            assert all(getattr(node.effect, q)[i] == 0.0 for i in early)


@PROPERTY
@given(seed=SEEDS, magnitude=st.floats(min_value=0.05, max_value=0.3))
def test_scaling(cut_spec: ScenarioSpec, seed: int, magnitude: float) -> None:
    def outcome(size: float) -> Outcome:
        return simulate_raw(set_slot(cut_spec, MAGNITUDE, point(size)), 500, seed).outcome

    single, double = outcome(magnitude), outcome(2.0 * magnitude)
    hop_one = [column(cut_spec, n.entity.entity_id) for n in cut_spec.nodes if n.hop == 1]
    demand = single.primary.demand[:, hop_one]
    assert np.all(demand <= 0.0)
    assert np.any(demand < 0.0)
    np.testing.assert_allclose(
        double.primary.demand[:, hop_one], 2.0 * demand, rtol=1e-9, atol=1e-12
    )
    np.testing.assert_allclose(double.primary.r1, 2.0 * single.primary.r1, rtol=1e-9, atol=1e-12)
    capped, beyond = outcome(0.6), outcome(1.2)
    np.testing.assert_allclose(beyond.primary.r1, capped.primary.r1, rtol=1e-9, atol=1e-12)


@PROPERTY
@given(seed=SEEDS)
def test_player(any_spec: ScenarioSpec, seed: int) -> None:
    slot_id = policy_slot(any_spec.players[0].player_id)
    slot = next(s for s in any_spec.slots if s.slot_id == slot_id)
    assert slot.policy is not None
    hold = [1.0 if a == "hold" else 0.0 for a in ACTION_IDS]
    rows = [r.model_copy(update={"probs": hold}) for r in slot.policy.rows]
    policy = slot.policy.model_copy(update={"rows": rows})
    holding = with_hash(
        any_spec.model_copy(
            update={
                "slots": [
                    s.model_copy(update={"policy": policy}) if s.slot_id == slot_id else s
                    for s in any_spec.slots
                ]
            }
        )
    )
    alone = with_hash(
        any_spec.model_copy(
            update={"players": [], "slots": [s for s in any_spec.slots if s.slot_id != slot_id]}
        )
    )
    np.testing.assert_allclose(
        simulate_raw(holding, 400, seed).final, simulate_raw(alone, 400, seed).final, atol=1e-9
    )
    snapshot = create_engine().simulate(any_spec, Stage.V1, 1, 100 + seed % 300)
    shares = {s.action_id: s.share for s in snapshot.players[0].histogram}
    assert sum(shares.values()) == pytest.approx(1.0, abs=1e-5)
    assert all(
        sc.probability == pytest.approx(shares[sc.scenario_id], abs=1e-9)
        for sc in snapshot.scenarios
    )


@settings(
    max_examples=4, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(data=st.data())
def test_voi(any_spec: ScenarioSpec, data: st.DataObject) -> None:
    edge = data.draw(st.sampled_from(any_spec.edges))
    pinned = set_slot(any_spec, exposure_slot(edge.edge_id), point(edge.exposure_mean))
    pinned = set_slot(pinned, PRICED_IN, point(0.05))
    slots = coverage(pinned)
    assert all(s.voi is not None and 0.0 <= s.voi <= 1.0 for s in slots)
    voi = {s.slot_id: s.voi for s in slots}
    assert voi[exposure_slot(edge.edge_id)] == 0.0
    assert voi[PRICED_IN] == 0.0
    shock = [v for k, v in voi.items() if k.startswith(SHOCK_FAMILY) and v]
    exposed = [v for k, v in voi.items() if not k.startswith(SHOCK_FAMILY) and v]
    assert shock
    assert exposed


@PROPERTY
@given(
    vol=st.floats(min_value=0.05, max_value=2.0),
    factor=st.floats(min_value=0.1, max_value=10.0),
    sessions=st.lists(st.floats(min_value=0.0, max_value=21.0), min_size=2, max_size=32),
)
def test_baseline(vol: float, factor: float, sessions: list[float]) -> None:
    s = np.array(sorted(sessions))
    width = half_width_80(vol, s)
    assert np.all(np.diff(width) >= 0.0)
    np.testing.assert_allclose(half_width_80(vol * factor, s), factor * width, rtol=1e-12)
