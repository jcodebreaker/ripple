import numpy as np
import pytest

from ripple_contracts.dists import Bernoulli, BernoulliParams, Dist, Normal, NormalParams
from ripple_contracts.enums import DistKind, EdgeType, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import (
    ANALOGUES,
    MAGNITUDE,
    PRICED_IN,
    EdgeField,
    EdgeId,
    EdgeSlot,
    PolicySlot,
)
from ripple_engine.params.dists import truncated_normal_mean
from ripple_engine.params.draws import Streams
from ripple_engine.params.registry import LEGACY
from ripple_engine.params.windows import Window
from ripple_engine.plan.model import compile_model, slot_ref
from ripple_engine.plan.sampling import draw, fix_slot, mean_draws, redraw, simulation_seed
from ripple_engine.spec.build import with_hash
from ripple_testing.app.fixture_engine import simulation_seed as fake_seed
from ripple_testing.engine import beta, few_events, point, set_slot


def normal(mu: float, sigma: float) -> Dist:
    return Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mu, sigma=sigma))


def test_seed_follows_the_spec_formula(key_spec: ScenarioSpec) -> None:
    assert simulation_seed(key_spec, Stage.FINAL, 10000) == fake_seed(key_spec, Stage.FINAL, 10000)
    assert simulation_seed(key_spec, Stage.V0, 2000) != simulation_seed(key_spec, Stage.FINAL, 2000)


def test_named_streams_are_stable_and_independent() -> None:
    streams = Streams(42)
    first = streams.uniforms("a", 100)
    assert np.array_equal(first, Streams(42).uniforms("a", 100))
    assert not np.array_equal(first, streams.uniforms("b", 100))
    assert not np.array_equal(first, Streams(43).uniforms("a", 100))


def test_uniforms_are_stratified() -> None:
    u = Streams(1).uniforms("x", 1000)
    counts = np.bincount(np.floor(u * 1000).astype(int), minlength=1000)
    assert np.all(counts == 1)
    assert u.min() > 0.0
    assert u.max() < 1.0


def test_adding_a_slot_leaves_other_draws_unchanged(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    trimmed = compile_model(
        key_spec.model_copy(
            update={"slots": [s for s in key_spec.slots if s.slot_id != str(MAGNITUDE)]}
        ),
        LEGACY,
    )
    full, short = draw(model, Streams(5), 300), draw(trimmed, Streams(5), 300)
    assert np.array_equal(full.exposure, short.exposure)
    assert np.array_equal(full.z[Window.FIRM_REACTION], short.z[Window.FIRM_REACTION])


def test_draw_shapes_and_ranges(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec, LEGACY)
    draws = draw(model, Streams(3), 200)
    edges = len(model.layout.edges)
    assert draws.exposure.shape == (200, edges)
    assert np.all((draws.exposure >= 0.0) & (draws.exposure <= 1.0))
    assert set(np.unique(draws.exists)) <= {0.0, 1.0}
    assert set(np.unique(draws.sign)) <= {-1.0, 1.0}
    assert np.all(draws.params.network.kappas[EdgeType.SUPPLIER] >= 0.0)
    assert np.all((draws.params.network.delta_hop >= 0.1) & (draws.params.network.delta_hop <= 0.9))
    assert np.all(draws.magnitude == 0.2)


def test_mean_draws_use_means(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    means = mean_draws(model)
    assert means.n == 1
    assert means.policy_expected
    assert means.priced_in[0] == pytest.approx(0.05)
    assert means.z[Window.FIRM_REACTION][0] == model.reaction.windows[Window.FIRM_REACTION].mu
    rival = [i for i, e in enumerate(model.layout.edges) if e.type == "rival"]
    assert means.sign[0, rival[0]] == pytest.approx(-0.2)


def test_mean_draws_truncate_and_clip_through_the_handles(key_spec: ScenarioSpec) -> None:
    moved = {"kappa_supplier": normal(-0.5, 1.0), "delta_hop": normal(2.0, 0.1)}
    params = [p.model_copy(update={"dist": moved.get(p.name, p.dist)}) for p in key_spec.params]
    spec = with_hash(key_spec.model_copy(update={"params": params}))
    network = mean_draws(compile_model(spec, LEGACY)).params.network
    assert network.kappas[EdgeType.SUPPLIER][0] == pytest.approx(truncated_normal_mean(-0.5, 1.0))
    assert network.kappas[EdgeType.SUPPLIER][0] > 0.0
    assert network.delta_hop[0] == 0.9


def test_fix_slot_replaces_only_that_slot(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = draw(model, Streams(9), 100)
    edge = model.layout.edges[0]
    fields: tuple[EdgeField, ...] = ("exposure", "exists")
    for suffix in fields:
        fixed = fix_slot(draws, model, EdgeSlot(edge.ref, suffix))
        matrix = getattr(fixed, suffix)
        assert np.unique(matrix[:, 0]).size == 1
        assert np.array_equal(matrix[:, 1:], getattr(draws, suffix)[:, 1:])
    rival = next(e for e in model.layout.edges if e.type == "rival")
    assert fix_slot(draws, model, EdgeSlot(rival.ref, "sign")) is not draws
    assert np.all(fix_slot(draws, model, PRICED_IN).priced_in == pytest.approx(0.05))
    assert np.all(fix_slot(draws, model, MAGNITUDE).magnitude == 0.0)
    assert np.all(
        fix_slot(draws, model, ANALOGUES).z[Window.FIRM_DRIFT]
        == model.reaction.windows[Window.FIRM_DRIFT].mu
    )
    assert fix_slot(draws, model, PolicySlot("peer_buyers")).policy_expected
    absent = EdgeId("absent", "edge", EdgeType.SUPPLIER)
    assert fix_slot(draws, model, EdgeSlot(absent, "exposure")) is draws


@pytest.mark.parametrize(
    "slot_id",
    [
        "shock:priced_in",
        "shock:analogues",
        "edge:nvda>tsmc:supplier:exposure",
        "edge:nvda>amd:rival:sign",
        "edge:nvda>amd:rival:exists",
        "edge:nope>gone:supplier:exists",
        "player:peer_buyers:policy",
    ],
)
def test_redraw_matches_a_full_draw(key_spec: ScenarioSpec, slot_id: str) -> None:
    changed = key_spec
    ref = slot_ref(slot_id)
    slot = next((s for s in key_spec.slots if s.slot_id == slot_id), None)
    if slot is not None and slot.dist is not None:
        changed = set_slot(
            key_spec,
            ref,
            Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.3))
            if isinstance(slot.dist, Bernoulli)
            else point(0.3),
        )
    if slot_id == str(ANALOGUES):
        changed = few_events(key_spec, 2)
    streams = Streams(11)
    model, other = compile_model(key_spec, LEGACY), compile_model(changed, LEGACY)
    fresh = redraw(draw(model, streams, 64), other, streams, ref)
    full = draw(other, streams, 64)
    for name in ("exposure", "exists", "sign", "priced_in", "magnitude", "policy_u"):
        assert np.array_equal(getattr(fresh, name), getattr(full, name))
    assert all(np.array_equal(fresh.z[k], full.z[k]) for k in full.z)


def test_magnitude_and_priced_in_use_separate_streams(cut_spec: ScenarioSpec) -> None:
    spec = set_slot(cut_spec, MAGNITUDE, beta(0.2, 20.0))
    draws = draw(compile_model(spec, LEGACY), Streams(6), 4000)
    assert np.unique(draws.magnitude).size > 100
    assert abs(np.corrcoef(draws.magnitude, draws.priced_in)[0, 1]) < 0.1
