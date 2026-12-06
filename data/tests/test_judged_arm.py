from datetime import UTC, datetime

import numpy as np

from ripple_contracts.enums import JudgeConfidence, SectorCall, SectorStrength
from ripple_contracts.judgement import neutral_link_judgement
from ripple_data.killtest.evaluate import FAIL, PASS, decide
from ripple_data.killtest.judged import day_arms, reading
from ripple_data.killtest.judged_runner import score_row
from ripple_data.killtest.judged_store import registration
from ripple_data.killtest.judged_verdict import judged_block, paired
from ripple_testing.data_judged import (
    ArmWorld,
    Readings,
    arm_world,
    at,
    number,
    random_readings,
    sector,
    true_readings,
)
from ripple_testing.fake_judgement import FAKE_MANIFEST

FREEZE = registration(FAKE_MANIFEST, datetime(2026, 12, 20, tzinfo=UTC), False)
type Json = dict[str, object]


def _rows(world: ArmWorld, readings: Readings, with_sector: bool = False) -> list[Json]:
    found = sector(SectorCall.WITH_HUB, SectorStrength.TYPICAL, JudgeConfidence.MEDIUM)
    records = world.records(readings, found if with_sector else None, FREEZE)
    return [score_row(world.inputs, c, r, with_scramble=True) for c, r in records]


def test_judgement_carrying_the_true_links_passes_and_j0_does_not() -> None:
    world = arm_world(seed=7, planted=True)
    rows = _rows(world, true_readings(world.edges), with_sector=True)
    block = judged_block(rows, {})
    verdict = at(block, "checkpoints", "20", "j_vs_b1")
    assert at(verdict, "verdict") == PASS
    assert number(verdict, "scramble", "p_scrambled") <= 0.01
    assert number(verdict, "scramble", "p_label_only") <= 0.01
    j0 = paired(rows, "J0", "B1")
    assert decide(j0.gain, j0.p_better, j0.ndcg_model, j0.ndcg_against, 0.0) != PASS
    assert at(block, "checkpoints", "20", "j_vs_j0", "verdict") == "supported"


def test_no_effect_world_fails_on_at_least_18_of_20_seeds() -> None:
    verdicts = []
    for seed in range(20):
        world = arm_world(seed=seed, planted=False, draws=100)
        rows = _rows(world, random_readings(world.edges, seed))
        verdicts.append(at(judged_block(rows, {}), "checkpoints", "20", "j_vs_b1", "verdict"))
    assert sum(v == FAIL for v in verdicts) >= 18


def test_neutral_readings_give_j_identical_to_j0() -> None:
    world = arm_world(seed=3, planted=True, n_days=4, draws=5)
    neutral = {
        e.edge_id: neutral_link_judgement(e.edge_id, "Nothing in the filing bears on this link.")
        for e in world.edges
    }
    for candidate, record in world.records(neutral, None, FREEZE):
        day = world.inputs.observe(candidate[1], candidate[2], candidate[0])
        found = reading(record)
        arms = day_arms(day, world.inputs.ids, world.edges, world.inputs.fit, found)
        assert found.informed
        assert np.array_equal(arms.values["J"], arms.values["J0"])
        assert np.array_equal(arms.values["Jkappa"], arms.values["J0"])
