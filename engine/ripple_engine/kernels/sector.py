import math

import numpy as np

from ripple_contracts.enums import ShockClass
from ripple_engine.arrays import FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.hub_reaction import DRIFT_SESSIONS
from ripple_engine.params.draws import Draws
from ripple_engine.params.priors import THEME_VOL
from ripple_engine.units import PERCENT


def theme_moves(
    shock_class: ShockClass,
    draws: Draws,
    hub_moves: tuple[FloatArray, FloatArray],
    scale: FloatArray,
) -> tuple[FloatArray, FloatArray]:
    r1, drift = hub_moves
    if shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        phi = draws.params.reaction.phi
        return phi * r1, phi * drift
    theme_vol = draws.params.reaction.theme_vol
    if theme_vol is None:
        raise InvalidSpecError(f"a spending cut needs the parameter {THEME_VOL}")
    sigma = theme_vol * PERCENT * scale
    first = draws.z["theme1"] * sigma
    return first, draws.z["theme20"] * sigma * math.sqrt(DRIFT_SESSIONS)


def theme_exposure(beta_theme: FloatArray, hub: int) -> FloatArray:
    betas = np.array(beta_theme, copy=True)
    betas[hub] = 0.0
    return betas
