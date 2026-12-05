import math

import numpy as np
import numpy.typing as npt
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import (
    EWMA_LAMBDA,
    GAP,
    abnormal,
    annualise,
    ewma_std,
    ewma_variance,
    log_returns,
    pair_with_previous,
    rolling_slope,
)

type FloatArray = npt.NDArray[np.float64]


def _series(values: FloatArray, start: str = "2024-01-01") -> FloatSeries:
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype="float64")


def test_rolling_slope_recovers_known_betas() -> None:
    rng = np.random.default_rng(3)
    x = _series(rng.normal(0, 0.01, 600))
    for beta in (0.4, 1.0, 1.7):
        y = beta * x + _series(rng.normal(0, 0.003, 600))
        slope = rolling_slope(y, x)
        assert slope.iloc[-1] == pytest.approx(beta, abs=0.08)
        assert slope.iloc[: 120 + GAP - 2].isna().all()


def test_abnormal_return_removes_the_market() -> None:
    rng = np.random.default_rng(4)
    market = _series(rng.normal(0, 0.01, 400))
    own = _series(rng.normal(0, 0.002, 400))
    r = 1.2 * market + own
    ar = abnormal(r, market, rolling_slope(r, market))
    valid = ar.dropna()
    assert len(valid) > 200
    assert float(np.corrcoef(valid, market.loc[valid.index])[0, 1]) == pytest.approx(0, abs=0.15)


@given(st.floats(min_value=0.01, max_value=1000.0))
def test_abnormal_returns_ignore_price_scale(scale: float) -> None:
    rng = np.random.default_rng(5)
    calendar = pd.bdate_range("2023-01-02", periods=300)
    market = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))), index=calendar)
    stock = pd.Series(20 * np.exp(np.cumsum(rng.normal(0, 0.02, 300))), index=calendar)
    rm = log_returns(market, calendar)
    base = log_returns(stock, calendar)
    scaled = log_returns(stock * scale, calendar)
    first = abnormal(base, rm, rolling_slope(base, rm))
    second = abnormal(scaled, rm, rolling_slope(scaled, rm))
    pd.testing.assert_series_equal(first, second, atol=1e-9, rtol=0)


@given(st.lists(st.floats(min_value=-0.5, max_value=0.5), min_size=1, max_size=60))
def test_ewma_variance_is_non_negative(values: list[float]) -> None:
    variance = ewma_variance(np.array(values, dtype=np.float64))
    assert (variance >= 0).all()


@given(st.floats(min_value=-0.2, max_value=0.2), st.integers(min_value=1, max_value=50))
def test_ewma_variance_of_a_constant_is_its_square(value: float, length: int) -> None:
    variance = ewma_variance(np.full(length, value, dtype=np.float64))
    assert np.allclose(variance, value * value)


def test_ewma_skips_missing_values() -> None:
    values = np.array([math.nan, 0.1, math.nan, 0.2], dtype=np.float64)
    variance = ewma_variance(values)
    assert math.isnan(variance[0])
    assert variance[1] == pytest.approx(0.01)
    assert variance[2] == pytest.approx(0.01)
    assert variance[3] == pytest.approx(EWMA_LAMBDA * 0.01 + (1 - EWMA_LAMBDA) * 0.04)
    std = ewma_std(_series(values))
    assert std.iloc[3] == pytest.approx(math.sqrt(variance[3]))


def test_log_returns_do_not_forward_fill() -> None:
    calendar = pd.bdate_range("2024-01-01", periods=5)
    prices = pd.Series([1.0, 2.0, 4.0], index=calendar[[0, 1, 3]])
    returns = log_returns(prices, calendar)
    assert returns.iloc[1] == pytest.approx(math.log(2))
    assert math.isnan(returns.iloc[2])
    assert math.isnan(returns.iloc[3])
    assert math.isnan(returns.iloc[4])


def test_pair_with_previous_us_session() -> None:
    us = pd.Series(
        [0.1, 0.2, 0.3],
        index=pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-04"]),
    )
    local = pd.DatetimeIndex(["2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06", "2024-01-20"])
    paired = pair_with_previous(us, local)
    assert paired.iloc[0] == pytest.approx(0.1)
    assert paired.iloc[1] == pytest.approx(0.2)
    assert paired.iloc[2] == pytest.approx(0.3)
    assert math.isnan(paired.iloc[3])
    assert math.isnan(paired.iloc[4])


def test_annualise() -> None:
    assert annualise(0.01) == pytest.approx(0.01 * math.sqrt(252))
