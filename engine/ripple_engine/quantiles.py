import math

import numpy as np

from ripple_contracts.enums import IvSource
from ripple_contracts.models import Band, Baseline, MarketState, QuantileSeries
from ripple_engine.arrays import FloatArray
from ripple_engine.timing import FINAL_SESSIONS, half_width_80
from ripple_engine.units import PERCENT, TRADING_DAYS

QUANTILES = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
QUANTILE_NAMES = ("p05", "p10", "p25", "p50", "p75", "p90", "p95")
BAND = (0.05, 0.10, 0.50, 0.90, 0.95)
BAND_NAMES = ("p05", "p10", "p50", "p90", "p95")
MEDIAN = QUANTILE_NAMES.index("p50")
DECIMALS = 6
PROXY_LABEL = "Usual range (volatility proxy)"
OPTIONS_LABEL = "Options range"


def effect_quantiles(block: FloatArray) -> FloatArray:
    return np.asarray(np.quantile(block, QUANTILES, axis=0), dtype=np.float64)


def band_quantiles(block: FloatArray) -> FloatArray:
    return np.asarray(np.quantile(block, BAND, axis=0), dtype=np.float64)


def rounded(values: FloatArray) -> list[float]:
    return [float(v) for v in np.round(values, DECIMALS) + 0.0]


def range_width(p10: float, p90: float) -> float:
    return p90 - p10


def round_one(value: float) -> float:
    return float(np.round(value, DECIMALS) + 0.0)


def quantile_series(values: FloatArray) -> QuantileSeries:
    columns = {name: rounded(values[i]) for i, name in enumerate(QUANTILE_NAMES)}
    return QuantileSeries(**columns)


def band(values: FloatArray) -> Band:
    columns = {name: rounded(values[i]) for i, name in enumerate(BAND_NAMES)}
    return Band(**columns)


def baseline(state: MarketState, sessions: FloatArray) -> Baseline:
    proxy = state.iv_source == IvSource.PROXY_EWMA_REALISED
    return Baseline(
        source=state.iv_source,
        label=PROXY_LABEL if proxy else OPTIONS_LABEL,
        implied_vol_annual=state.implied_vol_annual,
        half_width_80=rounded(half_width_80(state.implied_vol_annual, sessions)),
    )


def sigma_units(p50_final: float, implied_vol_annual: float) -> float:
    unit = implied_vol_annual * PERCENT * math.sqrt(FINAL_SESSIONS / TRADING_DAYS)
    return round_one(p50_final / unit) if unit > 0.0 else 0.0


def prob_down(final: FloatArray) -> float:
    return round_one(float(np.mean(final < 0.0))) if final.size else 0.0
