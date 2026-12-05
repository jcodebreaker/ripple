import math

import numpy as np
import numpy.typing as npt
import pandas as pd

from ripple_data.market.frames import FloatSeries

EWMA_LAMBDA = 0.94
WINDOW = 250
GAP = 21
MIN_OBS = 120
TRADING_DAYS = 252
MAX_PAIR_GAP_DAYS = 5

type FloatArray = npt.NDArray[np.float64]


def log_returns(prices: FloatSeries, calendar: pd.DatetimeIndex) -> FloatSeries:
    aligned = prices.reindex(calendar).astype("float64")
    positive = aligned.where(aligned > 0)
    return pd.Series(np.log(positive / positive.shift(1)), index=calendar, dtype="float64")


def ewma_variance(values: FloatArray, lam: float = EWMA_LAMBDA) -> FloatArray:
    out = np.full(values.shape, np.nan, dtype=np.float64)
    current = math.nan
    for i, x in enumerate(values):
        if not math.isnan(x):
            current = x * x if math.isnan(current) else lam * current + (1.0 - lam) * x * x
        out[i] = current
    return out


def ewma_std(series: FloatSeries, lam: float = EWMA_LAMBDA) -> FloatSeries:
    variance = ewma_variance(np.asarray(series.to_numpy(), dtype=np.float64), lam)
    return pd.Series(np.sqrt(variance), index=series.index, dtype="float64")


def rolling_slope(
    y: FloatSeries, x: FloatSeries, window: int = WINDOW, gap: int = GAP, min_obs: int = MIN_OBS
) -> FloatSeries:
    both = y.notna() & x.notna()
    ym = y.where(both)
    xm = x.where(both)
    cov = ym.rolling(window, min_periods=min_obs).cov(xm)
    var = xm.rolling(window, min_periods=min_obs).var()
    slope = cov / var.where(var > 0)
    return slope.shift(gap)


def abnormal(r: FloatSeries, factor: FloatSeries, beta: FloatSeries) -> FloatSeries:
    return r - beta * factor


def pair_with_previous(us_series: FloatSeries, local_calendar: pd.DatetimeIndex) -> FloatSeries:
    left = pd.DataFrame({"local": local_calendar})
    right = pd.DataFrame({"us": us_series.index, "value": us_series.to_numpy(dtype=np.float64)})
    merged = pd.merge_asof(
        left,
        right,
        left_on="local",
        right_on="us",
        direction="backward",
        allow_exact_matches=False,
    )
    stale = (merged["local"] - merged["us"]).dt.days > MAX_PAIR_GAP_DAYS
    reused = merged["us"].duplicated(keep="first")
    values = merged["value"].where(~(stale | reused))
    return pd.Series(values.to_numpy(dtype=np.float64), index=local_calendar, dtype="float64")


def annualise(daily: float) -> float:
    return daily * math.sqrt(TRADING_DAYS)
