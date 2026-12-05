import math
from dataclasses import replace

import numpy as np
import pytest

from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.base import Moves
from ripple_engine.kernels.sector import follow_hub, own_draws, sector_exposure, sector_moves
from ripple_engine.params.registry import LEGACY, SECTOR
from ripple_engine.params.windows import Window
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import channel_context

HUB = Moves(reaction=np.array([-4.0]), drift=np.array([-2.0]))


def test_key_person_sector_follows_the_hub_move(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = mean_draws(model)
    given = channel_context(model, draws)
    moves = follow_hub(given, HUB)
    assert sector_moves(given, HUB) == moves
    assert model.params.reaction.phi.name == "phi_theme:nvda"
    phi = draws.params.reaction.phi[0]
    assert moves.reaction[0] == pytest.approx(-4.0 * phi)
    assert moves.drift[0] == pytest.approx(-2.0 * phi)


def test_spend_cut_sector_uses_its_own_reaction(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec, LEGACY)
    draws = mean_draws(model)
    given = replace(channel_context(model, draws), kept=np.array([0.5]))
    moves = own_draws(given, SECTOR)
    assert sector_moves(given, HUB) == moves
    sigma = 0.019 * 100 * 0.5
    windows = model.reaction.windows
    assert moves.reaction[0] == pytest.approx(windows[Window.SECTOR_REACTION].mu * sigma)
    expected = windows[Window.SECTOR_DRIFT].mu * sigma * math.sqrt(20)
    assert moves.drift[0] == pytest.approx(expected)
    reaction = replace(draws.params.reaction, theme_vol=None)
    params = replace(draws.params, reaction=reaction)
    missing = replace(given, draws=replace(draws, params=params))
    with pytest.raises(InvalidSpecError, match="own-draws"):
        own_draws(missing, SECTOR)


def test_hub_gets_no_sector_exposure() -> None:
    assert sector_exposure(np.array([1.0, 2.0]), 0).tolist() == [0.0, 2.0]
