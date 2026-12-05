import math

import numpy as np
import pytest

from ripple_app.view.snapshot import baseline
from ripple_contracts.enums import IvSource
from ripple_contracts.models import ScenarioSpec
from ripple_engine.kernels.timing import half_width_80
from ripple_engine.simulate.quantiles import rounded


def test_baseline_labels(key_spec: ScenarioSpec) -> None:
    state = key_spec.nodes[0].state
    width = rounded(half_width_80(state.implied_vol_annual, np.array([0.0, 21.0])))
    base = baseline(state, width)
    assert base.label == "Usual range (volatility proxy)"
    assert base.half_width_80[1] == pytest.approx(1.2816 * 48 * math.sqrt(21 / 252), abs=1e-6)
    options = baseline(state.model_copy(update={"iv_source": IvSource.OPTIONS}), [1.0])
    assert options.label == "Options range"
