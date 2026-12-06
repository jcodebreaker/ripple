import itertools
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

import pytest

from ripple_contracts.enums import JudgeConfidence, JudgementFlag, SectorCall, SectorStrength
from ripple_contracts.judgement import theme_effect
from ripple_data.errors import DataError
from ripple_data.killtest.judged import UNINFORMED, informed
from ripple_data.killtest.judged_runner import walk
from ripple_data.killtest.judged_seals import Seals, chain_seals
from ripple_data.killtest.judged_store import registration
from ripple_data.killtest.scramble import THEME_GRID, grid_index
from ripple_data.killtest.tickets import score_bucket, ticket, write_tickets
from ripple_testing.data_forward import forward_world
from ripple_testing.data_judged import (
    HUB,
    ArmWorld,
    arm_world,
    hub_day_pack,
    judged_set,
    seal_all,
    sector,
    true_readings,
    world_edges,
)
from ripple_testing.fake_judgement import FAKE_MANIFEST

FREEZE = registration(FAKE_MANIFEST, datetime(2026, 12, 20, tzinfo=UTC), False)
LONG_AGO = date(2000, 1, 1)
BASELINES: tuple[Literal[1, -1], ...] = (1, -1)


def _world(baseline: Literal[1, -1] = 1) -> tuple[ArmWorld, Seals]:
    world = arm_world(seed=1, planted=True, n_days=3, draws=2)
    readings = true_readings(world.edges)
    packs = [hub_day_pack(HUB, c[2], world.edges, baseline=baseline) for c, _ in world.days]
    records = seal_all([(p, judged_set(p, readings)) for p in packs], FREEZE)
    return world, chain_seals(records, [FREEZE])


def test_walk_scores_after_registration_and_stops_for_prices_and_at_forty() -> None:
    world, seals = _world()
    days = [c[2] for c, _ in world.days]
    rows: list[dict[str, object]] = []
    assert walk(world.inputs, rows, seals, days[0]) == (2, None)
    assert [r["date"] for r in rows] == [d.isoformat() for d in days[1:]]
    late = replace(world.inputs, ready=lambda d: d < days[1])
    rows = []
    assert walk(late, rows, seals, LONG_AGO) == (1, f"waiting for prices for {days[1]}")
    full: list[dict[str, object]] = [{"date": f"d{k}", "informed": True} for k in range(40)]
    assert walk(world.inputs, full, seals, LONG_AGO) == (0, "final: 40 informed days are scored")


def test_walk_refuses_a_baseline_sign_that_differs_from_the_frozen_fit() -> None:
    world, seals = _world(baseline=-1)
    rows: list[dict[str, object]] = []
    added, status = walk(world.inputs, rows, seals, LONG_AGO)
    assert added == 0
    assert status is not None
    assert "baseline sign that differs from the v2.1 frozen fit" in status


@pytest.mark.parametrize("flag", sorted(JudgementFlag))
def test_a_day_is_informed_only_with_a_document_and_no_failure_flag(flag: JudgementFlag) -> None:
    edges = world_edges()
    pack = hub_day_pack(HUB, date(2027, 1, 4), edges)
    readings = true_readings(edges)
    record = seal_all([(pack, judged_set(pack, readings, flags=[flag]))], FREEZE)[0]
    assert informed(record) is (flag not in UNINFORMED)
    bare = hub_day_pack(HUB, date(2027, 1, 4), edges, informed=False)
    assert not informed(seal_all([(bare, judged_set(bare, readings))], FREEZE)[0])


def test_the_scramble_grid_holds_every_theme_mean() -> None:
    assert len(THEME_GRID) == 17
    assert 1.0 in THEME_GRID
    for call, strength, confidence, baseline in itertools.product(
        SectorCall, SectorStrength, JudgeConfidence, BASELINES
    ):
        found = sector(call, strength, confidence)
        grid_index(theme_effect(found, baseline).mean)


def test_tickets_carry_no_figure_and_are_never_rewritten(tmp_path: Path) -> None:
    builder = forward_world()
    chosen = builder.day_sets().development[:2]
    tickets = [ticket(builder, c) for c in chosen]
    assert all(set(t) == {"hub", "date", "direction", "earnings", "score_bucket"} for t in tickets)
    assert not [v for t in tickets for v in t.values() if isinstance(v, float)]
    move = builder.hub_series[chosen[0][1]].ar
    assert tickets[0]["direction"] == ("up" if move.loc[str(chosen[0][2])] > 0 else "down")
    assert [score_bucket(s) for s in (3.0, 4.0, 6.0)] == ["large", "very large", "extreme"]
    assert len(write_tickets(tmp_path, tickets)) == 2
    assert write_tickets(tmp_path, tickets) == []
    flipped = {**tickets[0], "direction": "up" if tickets[0]["direction"] == "down" else "down"}
    with pytest.raises(DataError, match="never rewritten"):
        write_tickets(tmp_path, [flipped])
