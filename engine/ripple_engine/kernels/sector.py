import math

import numpy as np

from ripple_contracts.registry import FollowHub, OwnDraws, Windows
from ripple_engine.arrays import FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.base import Context, Moves
from ripple_engine.kernels.hub_reaction import DRIFT_SESSIONS
from ripple_engine.params.priors import THEME_VOL
from ripple_engine.params.registry import sector_rule
from ripple_engine.units import PERCENT


def followed(phi: FloatArray, move: FloatArray) -> FloatArray:
    return phi * move


def follow_hub(context: Context, hub: Moves) -> Moves:
    phi = context.draws.params.reaction.phi
    return Moves(reaction=followed(phi, hub.reaction), drift=followed(phi, hub.drift))


def own_draws(context: Context, windows: Windows) -> Moves:
    draws = context.draws
    theme_vol = draws.params.reaction.theme_vol
    if theme_vol is None:
        raise InvalidSpecError(f"an own-draws sector channel needs the parameter {THEME_VOL}")
    sigma = theme_vol * PERCENT * context.kept
    first = draws.z[windows.reaction] * sigma
    return Moves(reaction=first, drift=draws.z[windows.drift] * sigma * math.sqrt(DRIFT_SESSIONS))


def sector_moves(context: Context, hub: Moves) -> Moves:
    match sector_rule(context.template):
        case FollowHub():
            return follow_hub(context, hub)
        case OwnDraws(windows=windows):
            return own_draws(context, windows)
        case None:
            still = np.zeros(context.draws.n)
            return Moves(reaction=still, drift=still)


def sector_exposure(beta_sector: FloatArray, hub: int) -> FloatArray:
    betas = np.array(beta_sector, copy=True)
    betas[hub] = 0.0
    return betas
