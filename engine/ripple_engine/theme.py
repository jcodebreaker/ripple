import math

import numpy as np

from ripple_contracts.enums import ShockClass
from ripple_engine.arrays import FloatArray
from ripple_engine.base_reaction import DRIFT_SESSIONS
from ripple_engine.errors import InvalidSpecError
from ripple_engine.priors import THEME_VOL
from ripple_engine.sampling import Draws
from ripple_engine.units import PERCENT


def theme_moves(
    shock_class: ShockClass,
    phi_name: str,
    draws: Draws,
    hub_moves: tuple[FloatArray, FloatArray],
    scale: FloatArray,
) -> tuple[FloatArray, FloatArray]:
    r1, drift = hub_moves
    if shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        phi = draws.param(phi_name)
        return phi * r1, phi * drift
    if THEME_VOL not in draws.params:
        raise InvalidSpecError(f"a spending cut needs the parameter {THEME_VOL}")
    sigma = draws.param(THEME_VOL) * PERCENT * scale
    first = draws.z["theme1"] * sigma
    return first, draws.z["theme20"] * sigma * math.sqrt(DRIFT_SESSIONS)


def theme_exposure(beta_theme: FloatArray, hub: int) -> FloatArray:
    betas = np.array(beta_theme, copy=True)
    betas[hub] = 0.0
    return betas
