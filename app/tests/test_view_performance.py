import time
from collections.abc import Callable

import pytest

from ripple_app.view.diff import diff
from ripple_contracts.dists import Beta
from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import PRICED_IN, parse_slot_ref
from ripple_testing import make_snapshot
from ripple_testing.engine import beta, fresh_spec, set_slot, wide_kb

pytestmark = pytest.mark.benchmark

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
        assert isinstance(slot.dist, Beta)
        mean = slot.dist.params.mean
        ref = parse_slot_ref(slot.slot_id)
        assert ref is not None
        spec = set_slot(spec, ref, beta(min(0.9, 1.5 * mean), 4.0 * slot.n_eff))
    return spec


def best_of(action: Callable[[], object], repeats: int) -> float:
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        action()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize(("n_runs", "budget"), [(2000, 0.5), (10_000, 1.0)])
def test_diff_budget(
    wide_spec: ScenarioSpec, revised_spec: ScenarioSpec, n_runs: int, budget: float
) -> None:
    first = make_snapshot(wide_spec, Stage.V1, 1, n_runs)
    second = make_snapshot(revised_spec, Stage.FINAL, 2, n_runs)
    assert len(diff(wide_spec, first, revised_spec, second)) > 0
    assert best_of(lambda: diff(wide_spec, first, revised_spec, second), 2) < budget


def test_same_spec_diff_budget(wide_spec: ScenarioSpec) -> None:
    first = make_snapshot(wide_spec, Stage.V1, 1, 2000)
    second = make_snapshot(wide_spec, Stage.FINAL, 2, 10_000)
    assert best_of(lambda: diff(wide_spec, first, wide_spec, second), 5) < 0.01
