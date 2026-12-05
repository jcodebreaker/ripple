import numpy as np
import pytest

from ripple_contracts.grid import scenario_grid
from ripple_contracts.models import ScenarioSpec
from ripple_engine.kernels.timing import (
    arrival,
    drift_ramp,
    elapsed_sessions,
    grid_index,
    half_width_80,
    player_ramp,
    started,
)

T = np.array([g.t_hours for g in scenario_grid()])


def test_sessions() -> None:
    grid = scenario_grid()
    assert elapsed_sessions(grid[1]) == pytest.approx(0.25 / 23.5)
    assert elapsed_sessions(grid[10]) == 1.0
    assert elapsed_sessions(grid[-1]) == 21.0


def test_arrival_matches_weibull_form() -> None:
    curve = arrival(T, np.array([0.05]), np.array([[0.75]]), np.array([[1.0]]))[0, 0]
    assert curve[0] == 0.0
    assert curve[2] == pytest.approx(1 - np.exp(-(1.0 - 0.05) / 0.75))
    assert started(T, np.array([17.0]))[0].tolist() == (T > 17.0).tolist()


def test_ramps() -> None:
    ramp = drift_ramp(T)
    assert ramp[T <= 23.5].max() == 0.0
    assert ramp[-1] == 1.0
    assert ramp[11] == pytest.approx(np.sqrt((47.5 - 23.5) / 696.5))
    late = player_ramp(T, 48.0, np.array([72.0]))[0]
    assert late[T <= 48.0].max() == 0.0
    assert late[-1] == pytest.approx(1 - np.exp(-(720 - 48) / 72))


def test_half_width() -> None:
    width = half_width_80(0.4, np.array([0.0, 21.0]))
    assert width[0] == 0.0
    assert width[1] == pytest.approx(1.2816 * 40 * np.sqrt(21 / 252))


def test_grid_index(key_spec: ScenarioSpec) -> None:
    assert grid_index(key_spec, 0.25) == 1
    assert grid_index(key_spec, 23.5) == 10
    assert grid_index(key_spec, 2.6) == 3
