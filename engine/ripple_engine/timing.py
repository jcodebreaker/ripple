import numpy as np

from ripple_contracts.enums import GridKind
from ripple_contracts.models import GridPoint, ScenarioSpec
from ripple_engine.arrays import BoolArray, FloatArray
from ripple_engine.units import PERCENT, TRADING_DAYS

FIRST_CLOSE_HOURS = 23.5
HORIZON_HOURS = 720.0
FINAL_SESSIONS = 21.0


def elapsed_sessions(point: GridPoint) -> float:
    if point.kind == GridKind.INTRADAY:
        return point.t_hours / FIRST_CLOSE_HOURS
    return float(point.us_sessions)


def started(t_hours: FloatArray, onset: FloatArray) -> BoolArray:
    return np.asarray(t_hours[None, :] > onset[:, None], dtype=np.bool_)


def arrival(
    t_hours: FloatArray, onset: FloatArray, tau: FloatArray, shape: FloatArray
) -> FloatArray:
    lag = np.maximum(t_hours[None, None, :] - onset[None, :, None], 0.0)
    scaled = lag / np.maximum(tau[:, :, None], 1e-12)
    curve = -np.expm1(-np.power(scaled, shape[:, :, None]))
    return np.where(started(t_hours, onset)[None, :, :], curve, 0.0)


def drift_ramp(t_hours: FloatArray) -> FloatArray:
    span = HORIZON_HOURS - FIRST_CLOSE_HOURS
    return np.sqrt(np.clip((t_hours - FIRST_CLOSE_HOURS) / span, 0.0, 1.0))


def player_ramp(t_hours: FloatArray, decision_hours: float, tau: FloatArray) -> FloatArray:
    lag = np.maximum(t_hours[None, :] - decision_hours, 0.0)
    curve = -np.expm1(-lag / np.maximum(tau[:, None], 1e-12))
    return np.where(t_hours[None, :] > decision_hours, curve, 0.0)


def half_width_80(implied_vol_annual: float, sessions: FloatArray) -> FloatArray:
    return 1.2816 * implied_vol_annual * PERCENT * np.sqrt(sessions / TRADING_DAYS)


def grid_index(spec: ScenarioSpec, t_hours: float) -> int:
    return max((g.i for g in spec.grid if g.t_hours <= t_hours), default=0)
