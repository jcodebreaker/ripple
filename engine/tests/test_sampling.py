import numpy as np
import pytest

from ripple_contracts.enums import DistKind, Stage
from ripple_contracts.models import Dist, ScenarioSpec
from ripple_contracts.testing.fake_engine import simulation_seed as fake_seed
from ripple_engine.ids import ANALOGUES, MAGNITUDE, PRICED_IN, policy_slot
from ripple_engine.model import compile_model
from ripple_engine.sampling import Streams, draw, fix_slot, mean_draws, redraw, simulation_seed
from ripple_engine.testing import beta, few_events, point, set_slot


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
    model = compile_model(key_spec)
    trimmed = compile_model(
        key_spec.model_copy(update={"slots": [s for s in key_spec.slots if s.slot_id != MAGNITUDE]})
    )
    full, short = draw(model, Streams(5), 300), draw(trimmed, Streams(5), 300)
    assert np.array_equal(full.exposure, short.exposure)
    assert np.array_equal(full.z["firm1"], short.z["firm1"])


def test_draw_shapes_and_ranges(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec)
    draws = draw(model, Streams(3), 200)
    edges = len(model.layout.edges)
    assert draws.exposure.shape == (200, edges)
    assert np.all((draws.exposure >= 0.0) & (draws.exposure <= 1.0))
    assert set(np.unique(draws.exists)) <= {0.0, 1.0}
    assert set(np.unique(draws.sign)) <= {-1.0, 1.0}
    assert np.all(draws.param("kappa_supplier") >= 0.0)
    assert np.all((draws.param("delta_hop") >= 0.1) & (draws.param("delta_hop") <= 0.9))
    assert np.all(draws.magnitude == 0.2)


def test_mean_draws_use_means(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    means = mean_draws(model)
    assert means.n == 1
    assert means.policy_expected
    assert means.priced_in[0] == pytest.approx(0.05)
    assert means.z["firm1"][0] == model.reaction.windows["firm1"].mu
    rival = [i for i, e in enumerate(model.layout.edges) if e.type == "rival"]
    assert means.sign[0, rival[0]] == pytest.approx(-0.2)


def test_fix_slot_replaces_only_that_slot(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    draws = draw(model, Streams(9), 100)
    edge = model.layout.edges[0]
    for suffix in ("exposure", "exists"):
        fixed = fix_slot(draws, model, f"edge:{edge.edge_id}:{suffix}")
        matrix = getattr(fixed, suffix)
        assert np.unique(matrix[:, 0]).size == 1
        assert np.array_equal(matrix[:, 1:], getattr(draws, suffix)[:, 1:])
    rival = next(e for e in model.layout.edges if e.type == "rival")
    assert fix_slot(draws, model, f"edge:{rival.edge_id}:sign") is not draws
    assert np.all(fix_slot(draws, model, PRICED_IN).priced_in == pytest.approx(0.05))
    assert np.all(fix_slot(draws, model, MAGNITUDE).magnitude == 0.0)
    assert np.all(
        fix_slot(draws, model, ANALOGUES).z["firm20"] == model.reaction.windows["firm20"].mu
    )
    assert fix_slot(draws, model, policy_slot("peer_buyers")).policy_expected
    assert fix_slot(draws, model, "edge:absent>edge:supplier:exposure") is draws
    assert fix_slot(draws, model, "unknown") is draws


@pytest.mark.parametrize(
    "slot_id",
    [
        PRICED_IN,
        ANALOGUES,
        "edge:nvda>tsmc:supplier:exposure",
        "edge:nvda>amd:rival:sign",
        "edge:nvda>amd:rival:exists",
        "edge:nope:exists",
        "player:peer_buyers:policy",
    ],
)
def test_redraw_matches_a_full_draw(key_spec: ScenarioSpec, slot_id: str) -> None:
    changed = key_spec
    slot = next((s for s in key_spec.slots if s.slot_id == slot_id), None)
    if slot is not None and slot.dist is not None:
        changed = set_slot(
            key_spec,
            slot_id,
            Dist(kind=slot.dist.kind, params={"p": 0.3})
            if slot.dist.kind == DistKind.BERNOULLI
            else point(0.3),
        )
    if slot_id == ANALOGUES:
        changed = few_events(key_spec, 2)
    streams = Streams(11)
    model, other = compile_model(key_spec), compile_model(changed)
    fresh = redraw(draw(model, streams, 64), other, streams, slot_id)
    full = draw(other, streams, 64)
    for name in ("exposure", "exists", "sign", "priced_in", "magnitude", "policy_u"):
        assert np.array_equal(getattr(fresh, name), getattr(full, name))
    assert all(np.array_equal(fresh.z[k], full.z[k]) for k in full.z)


def test_magnitude_and_priced_in_use_separate_streams(cut_spec: ScenarioSpec) -> None:
    spec = set_slot(cut_spec, MAGNITUDE, beta(0.2, 20.0))
    draws = draw(compile_model(spec), Streams(6), 4000)
    assert np.unique(draws.magnitude).size > 100
    assert abs(np.corrcoef(draws.magnitude, draws.priced_in)[0, 1]) < 0.1
