import math

import numpy as np
import pytest

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.model import compile_model
from ripple_engine.sampling import mean_draws
from ripple_engine.theme import theme_exposure, theme_moves


def test_key_person_theme_scales_the_hub_move(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    draws = mean_draws(model)
    f1, fd = theme_moves(
        ShockClass.KEY_PERSON_DEPARTURE,
        model.phi_name,
        draws,
        (np.array([-4.0]), np.array([-2.0])),
        np.ones(1),
    )
    phi = draws.param("phi_theme:nvda")[0]
    assert f1[0] == pytest.approx(-4.0 * phi)
    assert fd[0] == pytest.approx(-2.0 * phi)


def test_spend_cut_theme_uses_its_own_reaction(cut_spec: ScenarioSpec) -> None:
    model = compile_model(cut_spec)
    draws = mean_draws(model)
    f1, fd = theme_moves(
        ShockClass.CUSTOMER_SPEND_CUT,
        model.phi_name,
        draws,
        (np.zeros(1), np.zeros(1)),
        np.array([0.5]),
    )
    sigma = 0.019 * 100 * 0.5
    assert f1[0] == pytest.approx(model.reaction.windows["theme1"].mu * sigma)
    assert fd[0] == pytest.approx(model.reaction.windows["theme20"].mu * sigma * math.sqrt(20))
    params = {k: v for k, v in draws.params.items() if k != "theme_vol_daily"}
    with pytest.raises(InvalidSpecError):
        theme_moves(
            ShockClass.CUSTOMER_SPEND_CUT,
            model.phi_name,
            type(draws)(**{**draws.__dict__, "params": params}),
            (np.zeros(1), np.zeros(1)),
            np.ones(1),
        )


def test_hub_gets_no_theme_exposure() -> None:
    assert theme_exposure(np.array([1.0, 2.0]), 0).tolist() == [0.0, 2.0]
