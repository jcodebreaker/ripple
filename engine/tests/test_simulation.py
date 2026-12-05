import math

import numpy as np
import pytest

from ripple_contracts.models import ScenarioSpec
from ripple_engine.kernels.hub_reaction import hub_reaction
from ripple_engine.params.draws import Streams
from ripple_engine.params.registry import LEGACY
from ripple_engine.params.windows import Window
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import draw, mean_draws
from ripple_engine.simulate.run import channel_context, is_active, run, severity


def test_hub_moves_follow_section_eight_two(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = mean_draws(model)
    given = channel_context(model, draws)
    moves = hub_reaction(given)
    r1, drift, kept = moves.reaction, moves.drift, given.kept
    sigma = 0.48 / math.sqrt(252) * 100
    assert kept[0] == pytest.approx(0.95)
    assert r1[0] == pytest.approx(model.reaction.windows[Window.FIRM_REACTION].mu * sigma * 0.95)
    assert drift[0] == pytest.approx(
        model.reaction.windows[Window.FIRM_DRIFT].mu * sigma * math.sqrt(20) * 0.95
    )


def test_run_shapes_and_hub_isolation(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    outcome = run(model, draw(model, Streams(4), 300))
    hub = model.layout.hub
    assert outcome.primary.g.shape == (300, model.layout.n_nodes)
    assert np.all(outcome.primary.g[:, hub] == 0.0)
    assert np.all(outcome.primary.demand == 0.0)
    assert outcome.tau.shape == (300, 3)
    assert np.allclose(outcome.weights.sum(axis=1), 1.0)
    assert set(np.unique(outcome.action)) <= {0, 1, 2}


def test_spend_cut_demand_and_severity(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec, LEGACY)
    draws = mean_draws(model)
    outcome = run(model, draws)
    nvda = model.layout.index("nvda")
    expected = -draws.params.network.kappa_rev[0] * 0.16 * 0.98 * 0.2 * 100
    assert outcome.primary.demand[0, nvda] == pytest.approx(expected)
    assert severity(model, draws)[0] == abs(model.reaction.windows[Window.SECTOR_REACTION].mu)
    assert is_active(outcome.primary)[0]


def test_no_player_means_no_secondary_shock(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec.model_copy(update={"players": []}), LEGACY)
    outcome = run(model, draw(model, Streams(4), 100))
    assert np.all(outcome.sec == 0.0)
    assert np.all(outcome.action == 0)
