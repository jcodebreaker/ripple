import copy
import json
from itertools import product
from pathlib import Path

import pytest

from ripple_contracts.world import (
    WORLD_SPEC_HASH_EXCLUDED,
    Channel,
    ChannelDirection,
    ChannelJudgement,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    EventType,
    Horizon,
    NewsCall,
    NewsVersionCall,
    Spread,
    WorldSpec,
    channel_modifier,
    expected_multiplier,
    feature_mismatches,
    match_weight,
    news_lead,
    spread_category,
    world_data_hash,
)
from ripple_testing.world_fixture import us_iran_conflict_specs

GRID_GOLDEN = Path(__file__).parent / "fixtures" / "wmap_grid.json"
type Json = dict[str, object]


def _r(value: float) -> float:
    return float(f"{value:.12g}")


def _grid() -> list[list[object]]:
    rows: list[list[object]] = []
    timings: list[ChannelTiming | None] = [None, *ChannelTiming]
    grid = product(ChannelReach, ChannelDirection, ChannelStrength, timings, Confidence)
    for reach, direction, strength, timing, confidence in grid:
        judgement = ChannelJudgement(
            version_id="yours",
            channel=Channel.OIL,
            reach=reach,
            direction=direction,
            strength=strength,
            timing=timing,
            confidence=confidence,
            rationale="Grid row.",
        )
        m = channel_modifier(judgement)
        key = [
            reach.value,
            direction.value,
            strength.value,
            None if timing is None else timing.value,
        ]
        numbers = [m.p_reach, m.p_flip, m.gain, m.h1_share, m.weight]
        rows.append([*key, confidence.value, m.active, *(_r(x) for x in numbers)])
    return rows


def test_channel_modifier_matches_its_golden_over_the_whole_grid() -> None:
    golden = json.loads(GRID_GOLDEN.read_text(encoding="utf-8"))
    assert _grid() == golden
    assert len(golden) == 4 * 3 * 5 * 4 * 3


def _judged(timing: ChannelTiming | None, direction: ChannelDirection) -> ChannelJudgement:
    return ChannelJudgement(
        version_id="yours",
        channel=Channel.OIL,
        reach=ChannelReach.YES,
        direction=direction,
        strength=ChannelStrength.TYPICAL,
        timing=timing,
        confidence=Confidence.MEDIUM,
        rationale="Timing check.",
    )


def test_timing_scales_the_first_session_only() -> None:
    gradual = channel_modifier(_judged(ChannelTiming.GRADUAL, ChannelDirection.SAME_AS_HISTORY))
    assert expected_multiplier(gradual, Horizon.H5) == 1.0
    assert expected_multiplier(gradual, Horizon.H20) == 1.0
    assert expected_multiplier(gradual, Horizon.H1) == pytest.approx(1.0 - 0.75 * 0.75)


def test_unclear_direction_widens_toward_a_coin_flip() -> None:
    unclear = channel_modifier(_judged(None, ChannelDirection.UNCLEAR))
    assert unclear.p_flip == pytest.approx(0.5 * 0.75)
    assert expected_multiplier(unclear, Horizon.H5) == pytest.approx(0.25)


def test_same_type_events_outrank_cross_type_events() -> None:
    version = {"intensity": "limited", "duration": "weeks", "chokepoint": "none", "us_role": "none"}
    opposite = {
        "intensity": "wide",
        "duration": "months",
        "chokepoint": "closed",
        "us_role": "direct",
    }
    conflict, strike = EventType.ARMED_CONFLICT, EventType.STRIKE_OR_ATTACK
    shared = {"target": "military", "retaliation": "none", "chokepoint": "none", "us_role": "none"}
    assert feature_mismatches(conflict, version, conflict, version) == 0
    assert feature_mismatches(conflict, version, conflict, opposite) == 4
    assert feature_mismatches(conflict, version, strike, shared) == 5
    ranked = sorted(
        [("cross", 5), ("same_far", 4), ("same_near", 1), ("same", 0)],
        key=lambda pair: -match_weight(pair[1], 1.0),
    )
    assert [name for name, _ in ranked] == ["same", "same_near", "same_far", "cross"]


@pytest.mark.parametrize(
    ("p50s", "spread"),
    [
        ([0.02, 0.025, 0.03], Spread.AGREE),
        ([0.01, 0.03], Spread.DIFFER_IN_SIZE),
        ([-0.01, 0.02], Spread.DIFFER_IN_DIRECTION),
        ([5e-7, -5e-7], Spread.AGREE),
        ([0.0, -0.0], Spread.AGREE),
        ([5e-7, 0.01], Spread.DIFFER_IN_SIZE),
        ([-0.02, -0.03], Spread.AGREE),
    ],
)
def test_spread_category(p50s: list[float], spread: Spread) -> None:
    assert spread_category(p50s) is spread


def _call(version_id: str, call: NewsCall, confidence: Confidence) -> NewsVersionCall:
    return NewsVersionCall(version_id=version_id, call=call, confidence=confidence)


def test_news_lead_needs_one_confident_pointer() -> None:
    points, low, medium = NewsCall.POINTS_TO, Confidence.LOW, Confidence.MEDIUM
    other = _call("yours", NewsCall.CONSISTENT, Confidence.HIGH)
    assert news_lead([_call("escalation", points, medium), other]) == "escalation"
    assert news_lead([_call("escalation", points, low), other]) is None
    two = [_call("escalation", points, medium), _call("yours", points, Confidence.HIGH)]
    assert news_lead(two) is None
    assert news_lead([other]) is None


def _yours_json() -> Json:
    spec = next(s for s in us_iran_conflict_specs() if s.version.version_id == "yours")
    data: Json = json.loads(spec.model_dump_json())
    return data


def _set(node: object, path: list[str]) -> None:
    head, rest = path[0], path[1:]
    if head == "*":
        assert isinstance(node, list)
        assert node
        for item in node:
            _set(item, rest)
        return
    assert isinstance(node, dict)
    assert head in node
    if rest:
        _set(node[head], rest)
    else:
        node[head] = "changed"


@pytest.mark.parametrize("path", WORLD_SPEC_HASH_EXCLUDED)
def test_each_excluded_path_leaves_the_hash_unchanged(path: str) -> None:
    data = _yours_json()
    changed = copy.deepcopy(data)
    _set(changed, path.split("."))
    assert changed != data
    assert world_data_hash(changed) == world_data_hash(data)


def _first_judgement(d: Json) -> Json:
    judgements = d["judgements"]
    assert isinstance(judgements, list)
    first = judgements[0]
    assert isinstance(first, dict)
    return first


def test_as_of_library_and_reach_move_the_hash() -> None:
    data = _yours_json()
    base = world_data_hash(data)
    moved = copy.deepcopy(data)
    event = moved["event"]
    assert isinstance(event, dict)
    event["as_of"] = "2026-12-03"
    assert world_data_hash(moved) != base
    assert world_data_hash({**data, "library_version": "fake-events-2"}) != base
    reach = copy.deepcopy(data)
    _first_judgement(reach)["reach"] = "yes"
    assert world_data_hash(reach) != base


def test_signed_zero_does_not_move_the_hash() -> None:
    data = _yours_json()
    plus, minus = copy.deepcopy(data), copy.deepcopy(data)
    _first_judgement(plus)["zero"] = 0.0
    _first_judgement(minus)["zero"] = -0.0
    assert world_data_hash(plus) == world_data_hash(minus)
    assert WorldSpec.model_validate_json(json.dumps(data)).input_hash == world_data_hash(data)
