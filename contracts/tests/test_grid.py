from ripple_contracts.enums import GridKind
from ripple_contracts.grid import scenario_grid


def test_grid_has_thirty_two_ordered_points() -> None:
    grid = scenario_grid()
    assert len(grid) == 32
    assert [p.i for p in grid] == list(range(32))
    times = [p.t_hours for p in grid]
    assert times == sorted(times)
    assert times[0] == 0.0
    assert times[-1] == 720.0


def test_grid_kinds_and_sessions() -> None:
    grid = scenario_grid()
    intraday = [p for p in grid if p.kind == GridKind.INTRADAY]
    closes = [p for p in grid if p.kind == GridKind.CLOSE]
    assert [p.t_hours for p in intraday] == [0, 0.25, 1, 2.5, 3.5, 6, 9, 17, 18, 20]
    assert all(p.us_sessions == 0 for p in intraday)
    assert [p.us_sessions for p in closes] == [*range(1, 22), 21]
    assert closes[0].t_hours == 23.5
    assert closes[-2].t_hours == 695.5


def test_grid_labels() -> None:
    grid = scenario_grid()
    assert grid[0].label == "Now"
    assert grid[1].label is None
    assert grid[10].label == "Day 1"
    assert grid[-1].label == "Day 30"
