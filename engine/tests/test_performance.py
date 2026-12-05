import time
from collections.abc import Callable

import pytest

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_engine import create_engine
from ripple_testing.engine import fresh_spec, wide_kb

pytestmark = pytest.mark.benchmark

NODES = 42


@pytest.fixture(scope="module")
def wide_spec() -> ScenarioSpec:
    spec = fresh_spec(ShockClass.KEY_PERSON_DEPARTURE, wide_kb(NODES, 7))
    assert len(spec.nodes) == NODES
    return spec


def best_of(action: Callable[[], object], repeats: int) -> float:
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        action()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize(("n_runs", "budget"), [(2000, 0.5), (10_000, 2.0)])
def test_simulation_budget(wide_spec: ScenarioSpec, n_runs: int, budget: float) -> None:
    engine = create_engine()
    elapsed = best_of(lambda: engine.simulate(wide_spec, Stage.FINAL, n_runs), 3)
    assert elapsed < budget


def test_coverage_budget(wide_spec: ScenarioSpec) -> None:
    engine = create_engine()
    assert best_of(lambda: engine.coverage(wide_spec), 2) < 3.0
