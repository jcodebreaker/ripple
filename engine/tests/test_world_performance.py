import time

import pytest

from ripple_contracts.enums import Stage
from ripple_contracts.world import WorldSpec, with_world_hash
from ripple_engine import SHIPPED_WORLD_REGISTRY, simulate_world, with_world_registry
from ripple_testing.world_fixture import us_iran_conflict_specs

pytestmark = pytest.mark.benchmark

TARGETS = 60
RUNS = 10_000
BUDGET = 2.0


def widened(spec: WorldSpec) -> WorldSpec:
    targets, kept = [], []
    for i in range(TARGETS):
        base = spec.targets[i % len(spec.targets)]
        target_id = f"{base.target_id}_{i:02d}"
        targets.append(
            base.model_copy(
                update={
                    "row": base.row.model_copy(update={"target_id": target_id}),
                    "sensitivity": base.sensitivity.model_copy(update={"target_id": target_id}),
                    "record": base.record.model_copy(update={"target_id": target_id}),
                }
            )
        )
        kept.append(
            spec.selection.kept[i % len(spec.targets)].model_copy(update={"target_id": target_id})
        )
    targets.sort(key=lambda t: t.target_id)
    kept.sort(key=lambda k: k.target_id)
    selection = spec.selection.model_copy(
        update={"kept": kept, "left_out": [], "considered": TARGETS}
    )
    wide = spec.model_copy(update={"targets": targets, "selection": selection})
    return with_world_registry(with_world_hash(wide), SHIPPED_WORLD_REGISTRY)


def test_three_versions_of_sixty_targets_run_inside_the_budget() -> None:
    specs = [widened(s) for s in us_iran_conflict_specs()]
    assert all(len(s.targets) == TARGETS for s in specs)
    times = []
    for _ in range(3):
        start = time.perf_counter()
        simulate_world(specs, Stage.FINAL, RUNS)
        times.append(time.perf_counter() - start)
    assert min(times) < BUDGET
