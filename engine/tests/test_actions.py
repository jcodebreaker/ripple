import numpy as np

from ripple_contracts.models import ScenarioSpec
from ripple_engine.kernels.actions import (
    buckets,
    choose,
    expected,
    first_impulse,
    impulses,
    one_hot,
    player_config,
)
from ripple_engine.kernels.layout import build_layout
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws

POLICY = np.array([[0.85, 0.10, 0.05], [0.70, 0.20, 0.10], [0.50, 0.30, 0.20]])


def test_buckets_follow_severity_thresholds() -> None:
    assert buckets(np.array([0.0, 0.99, 1.0, 2.0, 2.01])).tolist() == [0, 0, 1, 1, 2]


def test_choose_uses_cumulative_probabilities() -> None:
    u = np.array([0.1, 0.8, 0.95, 0.95])
    bucket = np.array([1, 1, 1, 1])
    active = np.array([True, True, True, False])
    assert choose(POLICY, bucket, u, active).tolist() == [0, 1, 2, 0]


def test_expected_weights() -> None:
    weights = expected(POLICY, np.array([2, 2]), np.array([True, False]))
    assert np.allclose(weights, [[0.5, 0.3, 0.2], [1.0, 0.0, 0.0]])
    assert np.allclose(one_hot(np.array([2])), [[0.0, 0.0, 1.0]])


def test_key_person_config_and_impulses(key_spec: ScenarioSpec) -> None:
    layout = build_layout(key_spec)
    model = compile_model(key_spec, LEGACY)
    config = player_config(key_spec, layout, model.slots, model.template.player)
    assert config is not None
    impulse = [layout.edges[i].edge_id for i in np.flatnonzero(config.impulse_edges)]
    assert impulse == ["meta>nvda:supplier", "msft>nvda:supplier"]
    assert config.bonus_edges.sum() == 2
    draws = mean_draws(model)
    base = np.ones((1, len(layout.edges)))
    cut = (np.array([0.1]), np.array([0.05]))
    trim, counter = impulses(config, layout, base, draws.exposure, cut)
    assert trim[0, layout.hub] == -0.2
    share = 0.16 + 0.09
    rivals = [layout.index("amd"), layout.index("avgo")]
    assert np.allclose(counter[0, rivals], 0.1 * share)
    mixed = first_impulse(np.array([[0.5, 0.25, 0.25]]), trim, counter)
    assert np.allclose(mixed, 0.25 * trim + 0.25 * counter)


def test_spend_cut_impulses(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec, LEGACY)
    config = model.player
    assert config is not None
    base = np.ones((1, len(model.layout.edges)))
    trim, counter = impulses(config, model.layout, base, base, (np.array([0.1]), np.array([0.05])))
    assert trim[0, model.layout.index("nvda")] == -0.1
    assert counter[0, model.layout.index("nvda")] == 0.05
    assert not config.bonus_edges.any()


def test_no_players_no_config(key_spec: ScenarioSpec) -> None:
    spec = key_spec.model_copy(update={"players": []})
    rule = LEGACY.templates[spec.shock.shock_class].player
    assert player_config(spec, build_layout(spec), {}, rule) is None
