import math

import numpy as np
import pytest

from ripple_engine.kernels.timing import half_width_80
from ripple_engine.simulate.quantiles import (
    prob_down,
    rounded,
    sigma_units,
)


def test_rounding_removes_negative_zero() -> None:
    assert rounded(np.array([-0.0, -1e-9, 1.23456789])) == [0.0, 0.0, 1.234568]
    assert math.copysign(1.0, rounded(np.array([-1e-9]))[0]) == 1.0


def test_usual_range_and_units() -> None:
    width = rounded(half_width_80(0.48, np.array([0.0, 21.0])))
    assert width[1] == pytest.approx(1.2816 * 48 * math.sqrt(21 / 252), abs=1e-6)
    assert sigma_units(-4.8, 0.48) == pytest.approx(-4.8 / (48 * math.sqrt(21 / 252)), abs=1e-6)
    assert sigma_units(1.0, 0.0) == 0.0
    assert prob_down(np.array([-1.0, 1.0, -2.0, 0.0])) == 0.5
    assert prob_down(np.zeros(0)) == 0.0
