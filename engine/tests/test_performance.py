import time
from collections.abc import Callable

import pytest

from ripple_contracts.enums import LagClass, ShockClass, Stage
from ripple_contracts.judgement import JudgedLink, LinkEffect, neutral_link_judgement
from ripple_contracts.models import ScenarioSpec
from ripple_engine import create_engine
from ripple_testing.engine import fresh_spec, wide_kb
from ripple_testing.fake_judgement import fake_judgement_set, first_hop_edges

pytestmark = pytest.mark.benchmark

NODES = 42
JUDGED_LINKS = 26
HEAVY = LinkEffect(
    p_reach=0.7, p_same=0.2, gain_mean=2.0, gain_sigma=0.5, lag_class=LagClass.DRIFT, weight=0.75
)


@pytest.fixture(scope="module")
def wide_spec() -> ScenarioSpec:
    spec = fresh_spec(ShockClass.KEY_PERSON_DEPARTURE, wide_kb(NODES, 7))
    assert len(spec.nodes) == NODES
    return spec


@pytest.fixture(scope="module")
def judged_spec() -> ScenarioSpec:
    kb = wide_kb(NODES, 7, JUDGED_LINKS)
    spec = fresh_spec(ShockClass.KEY_PERSON_DEPARTURE, kb)
    edges = first_hop_edges(spec)
    assert len(edges) == JUDGED_LINKS
    links = [
        JudgedLink(judgement=neutral_link_judgement(e.edge_id, "A reading."), effect=HEAVY)
        for e in edges
    ]
    found = fake_judgement_set(spec, kb).model_copy(update={"links": links})
    judged = create_engine().apply_judgements(spec, found)
    assert sum(s.owner == "link_judge" for s in judged.slots) == 3 * JUDGED_LINKS + 1
    return judged


def best_of(action: Callable[[], object], repeats: int) -> float:
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        action()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize(("n_runs", "budget"), [(10_000, 2.0)])
def test_simulation_budget(wide_spec: ScenarioSpec, n_runs: int, budget: float) -> None:
    engine = create_engine()
    elapsed = best_of(lambda: engine.simulate(wide_spec, Stage.FINAL, n_runs), 3)
    assert elapsed < budget


def test_coverage_budget(wide_spec: ScenarioSpec) -> None:
    engine = create_engine()
    assert best_of(lambda: engine.coverage(wide_spec), 2) < 3.0


def test_judged_budgets(judged_spec: ScenarioSpec) -> None:
    engine = create_engine()
    assert best_of(lambda: engine.simulate(judged_spec, Stage.FINAL, 10_000), 3) < 2.0
    assert best_of(lambda: engine.coverage(judged_spec), 2) < 3.0
