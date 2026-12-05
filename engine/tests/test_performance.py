import time
from collections.abc import Callable

import pytest

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_engine import create_engine
from ripple_engine.ids import PRICED_IN
from ripple_engine.testing import beta, fresh_spec, set_slot, wide_kb

NODES = 42
CHANGED_SLOTS = 12


@pytest.fixture(scope="module")
def wide_spec() -> ScenarioSpec:
    spec = fresh_spec(ShockClass.KEY_PERSON_DEPARTURE, wide_kb(NODES, 7))
    assert len(spec.nodes) == NODES
    return spec


@pytest.fixture(scope="module")
def revised_spec(wide_spec: ScenarioSpec) -> ScenarioSpec:
    spec = set_slot(wide_spec, PRICED_IN, beta(0.2, 10.0))
    exposures = [s for s in wide_spec.slots if s.slot_id.endswith(":exposure")]
    for slot in exposures[: CHANGED_SLOTS - 1]:
        assert slot.dist is not None
        mean = slot.dist.params["mean"]
        spec = set_slot(spec, slot.slot_id, beta(min(0.9, 1.5 * mean), 4.0 * slot.n_eff))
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
    elapsed = best_of(lambda: engine.simulate(wide_spec, Stage.FINAL, 1, n_runs), 3)
    assert elapsed < budget


def test_coverage_budget(wide_spec: ScenarioSpec) -> None:
    engine = create_engine()
    assert best_of(lambda: engine.coverage(wide_spec), 2) < 3.0


@pytest.mark.parametrize(("n_runs", "budget"), [(2000, 0.5), (10_000, 1.0)])
def test_diff_budget(
    wide_spec: ScenarioSpec, revised_spec: ScenarioSpec, n_runs: int, budget: float
) -> None:
    engine = create_engine()
    first = engine.simulate(wide_spec, Stage.V1, 1, n_runs)
    second = engine.simulate(revised_spec, Stage.FINAL, 2, n_runs)
    assert len(engine.diff(wide_spec, first, revised_spec, second)) > 0
    assert best_of(lambda: engine.diff(wide_spec, first, revised_spec, second), 2) < budget


def test_same_spec_diff_budget(wide_spec: ScenarioSpec) -> None:
    engine = create_engine()
    first = engine.simulate(wide_spec, Stage.V1, 1, 2000)
    second = engine.simulate(wide_spec, Stage.FINAL, 2, 10_000)
    assert best_of(lambda: engine.diff(wide_spec, first, wide_spec, second), 5) < 0.01
