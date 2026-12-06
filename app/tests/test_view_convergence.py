from ripple_app.view.diff import MEDIAN_THRESHOLD, MEDIAN_WIDTH_SHARE, Finals, finals
from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec
from ripple_engine.sensitivity.diff import replay
from ripple_testing import make_snapshot

TOP = 5
FLOOR = 0.25
WIDTH_SHARE = 0.025
RESEEDINGS = 10


def tolerance(width: float) -> float:
    return max(FLOOR, WIDTH_SHARE * width)


def simulated(spec: ScenarioSpec, seed: int, n_runs: int) -> Finals:
    return finals(replay(spec, seed, n_runs), spec.shock.target_id)


def test_top_five_medians_converge(any_spec: ScenarioSpec) -> None:
    final = make_snapshot(any_spec, Stage.FINAL, 2, 10_000)
    for stage in (Stage.V0, Stage.V1):
        quick = {
            n.entity_id: n.effect.p50[-1] for n in make_snapshot(any_spec, stage, 1, 2000).nodes
        }
        for node in final.nodes[:TOP]:
            width = node.effect.p90[-1] - node.effect.p10[-1]
            assert abs(quick[node.entity_id] - node.effect.p50[-1]) < tolerance(width)
    for node in final.nodes:
        width = node.effect.p90[-1] - node.effect.p10[-1]
        assert tolerance(width) < max(MEDIAN_THRESHOLD, MEDIAN_WIDTH_SHARE * width)


def test_convergence_holds_across_reseedings(any_spec: ScenarioSpec) -> None:
    passed = 0
    for i in range(1, RESEEDINGS + 1):
        final = simulated(any_spec, 7919 * i, 10_000)
        quick = simulated(any_spec, 104_729 * i, 2000)
        top = sorted(final.rank, key=lambda k: final.rank[k])[:TOP]
        passed += all(
            abs(quick.median[k] - final.median[k]) < tolerance(final.width[k]) for k in top
        )
    assert passed == RESEEDINGS
