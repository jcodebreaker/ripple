import math

import numpy as np

from ripple_contracts.models import Band, QuantileSeries
from ripple_contracts.value_refs import EFFECT_QUANTILES, QUANTILE_PROBABILITY, TOTAL_QUANTILES
from ripple_engine.arrays import FloatArray
from ripple_engine.kernels.timing import FINAL_SESSIONS
from ripple_engine.units import PERCENT, TRADING_DAYS

QUANTILES = tuple(QUANTILE_PROBABILITY[name] for name in EFFECT_QUANTILES)
BAND = tuple(QUANTILE_PROBABILITY[name] for name in TOTAL_QUANTILES)
MEDIAN = EFFECT_QUANTILES.index("p50")
DECIMALS = 6


def effect_quantiles(block: FloatArray) -> FloatArray:
    return np.asarray(np.quantile(block, QUANTILES, axis=0), dtype=np.float64)


def band_quantiles(block: FloatArray) -> FloatArray:
    return np.asarray(np.quantile(block, BAND, axis=0), dtype=np.float64)


def rounded(values: FloatArray) -> list[float]:
    return [float(v) for v in np.round(values, DECIMALS) + 0.0]


def round_one(value: float) -> float:
    return float(np.round(value, DECIMALS) + 0.0)


def quantile_series(values: FloatArray) -> QuantileSeries:
    columns = {name: rounded(values[i]) for i, name in enumerate(EFFECT_QUANTILES)}
    return QuantileSeries(**columns)


def band(values: FloatArray) -> Band:
    columns = {name: rounded(values[i]) for i, name in enumerate(TOTAL_QUANTILES)}
    return Band(**columns)


def sigma_units(p50_final: float, implied_vol_annual: float) -> float:
    unit = implied_vol_annual * PERCENT * math.sqrt(FINAL_SESSIONS / TRADING_DAYS)
    return round_one(p50_final / unit) if unit > 0.0 else 0.0


def prob_down(final: FloatArray) -> float:
    return round_one(float(np.mean(final < 0.0))) if final.size else 0.0
