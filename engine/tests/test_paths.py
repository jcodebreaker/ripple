import itertools

import numpy as np

from ripple_contracts.models import ScenarioSpec
from ripple_engine.params.draws import Streams
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import draw
from ripple_engine.simulate.paths import (
    brownian,
    decision_hours,
    effect_block,
    final_effect,
    node_terms,
    summarise,
)
from ripple_engine.simulate.run import run


def test_summary_shapes_and_final_consistency(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    streams = Streams(11)
    draws = draw(model, streams, 400)
    outcome = run(model, draws)
    summary = summarise(model, outcome, streams, draws.params.recalibration)
    n, g = model.layout.n_nodes, len(key_spec.grid)
    assert summary.effect.shape == (7, n, g)
    assert summary.total.shape == (5, n, g)
    assert np.allclose(summary.final, final_effect(model, outcome))
    assert np.all(summary.effect[:, :, 0] == 0.0)


def test_hub_terms_are_its_own_reaction(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    outcome = run(model, draw(model, Streams(2), 50))
    terms = node_terms(model, outcome)
    assert np.array_equal(terms.fast[:, model.layout.hub], outcome.primary.r1)
    assert np.array_equal(terms.slow[:, model.layout.hub], outcome.primary.drift)


def test_brownian_paths_start_at_zero_and_scale_with_time() -> None:
    sessions = np.array([0.0, 1.0, 1.0, 5.0])
    paths = brownian(Streams(3), "x", 20000, sessions)
    assert np.all(paths[:, 0] == 0.0)
    assert np.array_equal(paths[:, 1], paths[:, 2])
    assert abs(paths[:, 3].var() - 5.0) < 0.2


def test_decision_hours_without_player(key_spec: ScenarioSpec) -> None:
    assert decision_hours(compile_model(key_spec, LEGACY)) == 48.0
    assert (
        decision_hours(compile_model(key_spec.model_copy(update={"players": []}), LEGACY)) == 720.0
    )


def test_node_noise_is_uncorrelated(key_spec: ScenarioSpec) -> None:
    sessions = compile_model(key_spec, LEGACY).layout.sessions
    streams = Streams(8)
    ends = [brownian(streams, k, 4000, sessions)[:, -1] for k in ("amd", "tsmc", "asml")]
    for first, second in itertools.combinations(ends, 2):
        assert abs(np.corrcoef(first, second)[0, 1]) < 0.1


def test_early_player_move_waits_for_each_node(key_spec: ScenarioSpec) -> None:
    player = key_spec.players[0].model_copy(update={"decision_t_hours": 0.5})
    model = compile_model(key_spec.model_copy(update={"players": [player]}), LEGACY)
    outcome = run(model, draw(model, Streams(4), 300))
    terms = node_terms(model, outcome)
    layout = model.layout
    effect = effect_block(model, outcome, terms, slice(0, layout.n_nodes), layout.t_hours)
    waiting = layout.t_hours[None, :] < layout.onset[:, None]
    assert np.any(waiting & (np.abs(terms.late).max(axis=0) > 0.0)[:, None])
    assert np.all(effect[:, waiting] == 0.0)
