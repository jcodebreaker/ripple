from ripple_contracts.grid import scenario_grid


def test_grid_has_thirty_two_ordered_points() -> None:
    grid = scenario_grid()
    assert len(grid) == 32
    assert [p.i for p in grid] == list(range(32))
    times = [p.t_hours for p in grid]
    assert times == sorted(times)
    assert times[0] == 0.0
    assert times[-1] == 720.0
