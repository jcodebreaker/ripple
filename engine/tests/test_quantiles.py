import math

import numpy as np
import pytest

from ripple_contracts.enums import IvSource
from ripple_contracts.models import ScenarioSpec
from ripple_engine.quantiles import (
    band,
    band_quantiles,
    baseline,
    effect_quantiles,
    prob_down,
    quantile_series,
    rounded,
    sigma_units,
)


def test_quantiles_and_series() -> None:
    block = np.arange(101, dtype=float)[:, None, None] * np.ones((1, 2, 3))
    values = effect_quantiles(block)
    assert values[:, 0, 0].tolist() == [5.0, 10.0, 25.0, 50.0, 75.0, 90.0, 95.0]
    series = quantile_series(values[:, 0, :])
    assert series.p50 == [50.0, 50.0, 50.0]
    totals = band(band_quantiles(block)[:, 0, :])
    assert (totals.p05[0], totals.p10[0], totals.p50[0], totals.p90[0], totals.p95[0]) == (
        5.0,
        10.0,
        50.0,
        90.0,
        95.0,
    )


def test_rounding_removes_negative_zero() -> None:
    assert rounded(np.array([-0.0, -1e-9, 1.23456789])) == [0.0, 0.0, 1.234568]
    assert math.copysign(1.0, rounded(np.array([-1e-9]))[0]) == 1.0


def test_baseline_and_units(key_spec: ScenarioSpec) -> None:
    state = key_spec.nodes[0].state
    base = baseline(state, np.array([0.0, 21.0]))
    assert base.label == "Usual range (volatility proxy)"
    assert base.half_width_80[1] == pytest.approx(1.2816 * 48 * math.sqrt(21 / 252), abs=1e-6)
    options = baseline(state.model_copy(update={"iv_source": IvSource.OPTIONS}), np.array([1.0]))
    assert options.label == "Options range"
    assert sigma_units(-4.8, 0.48) == pytest.approx(-4.8 / (48 * math.sqrt(21 / 252)), abs=1e-6)
    assert sigma_units(1.0, 0.0) == 0.0
    assert prob_down(np.array([-1.0, 1.0, -2.0, 0.0])) == 0.5
    assert prob_down(np.zeros(0)) == 0.0
