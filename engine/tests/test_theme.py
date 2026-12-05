import math
from dataclasses import replace

import numpy as np
import pytest

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.sector import theme_exposure, theme_moves
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws


def test_key_person_theme_scales_the_hub_move(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    draws = mean_draws(model)
    f1, fd = theme_moves(
        ShockClass.KEY_PERSON_DEPARTURE,
        draws,
        (np.array([-4.0]), np.array([-2.0])),
        np.ones(1),
    )
    assert model.params.reaction.phi.name == "phi_theme:nvda"
    phi = draws.params.reaction.phi[0]
    assert f1[0] == pytest.approx(-4.0 * phi)
    assert fd[0] == pytest.approx(-2.0 * phi)


def test_spend_cut_theme_uses_its_own_reaction(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec)
    draws = mean_draws(model)
    f1, fd = theme_moves(
        ShockClass.CUSTOMER_SPEND_CUT,
        draws,
        (np.zeros(1), np.zeros(1)),
        np.array([0.5]),
    )
    sigma = 0.019 * 100 * 0.5
    assert f1[0] == pytest.approx(model.reaction.windows["theme1"].mu * sigma)
    assert fd[0] == pytest.approx(model.reaction.windows["theme20"].mu * sigma * math.sqrt(20))
    reaction = replace(draws.params.reaction, theme_vol=None)
    params = replace(draws.params, reaction=reaction)
    with pytest.raises(InvalidSpecError):
        theme_moves(
            ShockClass.CUSTOMER_SPEND_CUT,
            replace(draws, params=params),
            (np.zeros(1), np.zeros(1)),
            np.ones(1),
        )


def test_hub_gets_no_theme_exposure() -> None:
    assert theme_exposure(np.array([1.0, 2.0]), 0).tolist() == [0.0, 2.0]
