import hashlib
import json
from collections.abc import Callable
from typing import get_args, get_origin

import pytest
from pydantic import BaseModel, ValidationError

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.world import (
    DEFAULT_RECORD_RULE,
    W_MAP_SHA256,
    WORLD_SPEC_HASH_EXCLUDED,
    AnalogueEvent,
    Channel,
    ChannelDirection,
    ChannelReach,
    ChannelStrength,
    Confidence,
    EventLibrary,
    Horizon,
    RecordRule,
    WorldEvent,
    WorldSpec,
    channel_modifier,
    expected_multiplier,
    is_neutral,
    neutral_judgement,
    record_weight,
    run_key,
    wmap_sha256,
    world_seed,
    world_spec_hash,
)
from ripple_testing.factories import make_shock, make_spec
from ripple_testing.specs import SPEC_FILES, load_spec
from ripple_testing.world_fakes import fake_library
from ripple_testing.world_fixture import us_iran_conflict_specs

type Json = dict[str, object]

SCENARIO_HASHES = {
    ShockClass.KEY_PERSON_DEPARTURE: (
        "0a2e780d15b2f10af75b759b975a3c3fd07ffcfddaa27cc1a4a696872a1e4f1c"
    ),
    ShockClass.CUSTOMER_SPEND_CUT: (
        "9cada93002148b4afb7bd3d37116a9837fc3fc5dce03c88e1c4794d05b118bff"
    ),
}
PINNED_W_MAP = "bb78fbdc605e6d04b179dc69e2a1c0f64521fd4466fa7767b140e1687969c775"
LIBRARY_FIELDS = {
    "event_id",
    "name",
    "event_type",
    "features",
    "first_session",
    "source_url",
    "publisher",
    "quote",
    "yardsticks_available",
}


@pytest.mark.parametrize("shock_class", list(SPEC_FILES))
def test_existing_scenario_spec_hashes_are_unchanged(shock_class: ShockClass) -> None:
    stored = load_spec(shock_class)
    built = make_spec(make_shock(shock_class))
    expected = SCENARIO_HASHES[shock_class]
    assert stored.input_hash == spec_input_hash(stored) == expected
    assert built.input_hash == spec_input_hash(built) == expected


def test_wmap_table_is_pinned_by_its_sha() -> None:
    assert wmap_sha256() == W_MAP_SHA256 == PINNED_W_MAP


def test_wmap_neutral_is_history_and_no_reach_contributes_nothing() -> None:
    plain = channel_modifier(neutral_judgement("yours", Channel.OIL, ChannelReach.YES))
    assert is_neutral(plain)
    assert expected_multiplier(plain, Horizon.H5) == 1.0
    off = channel_modifier(neutral_judgement("yours", Channel.OIL, ChannelReach.NO))
    assert not off.active
    assert expected_multiplier(off, Horizon.H5) == 0.0
    assert off.weight == 0.4


def test_wmap_confidence_shrinks_toward_history() -> None:
    base = neutral_judgement("yours", Channel.OIL, ChannelReach.UNLIKELY)
    sure = base.model_copy(
        update={
            "confidence": Confidence.HIGH,
            "direction": ChannelDirection.OPPOSITE,
            "strength": ChannelStrength.STRONGER,
        }
    )
    unsure = sure.model_copy(update={"confidence": Confidence.LOW})
    high, low = channel_modifier(sure), channel_modifier(unsure)
    assert (high.p_reach, high.gain, high.p_flip) == (0.30, 2.0, 0.94)
    assert low.p_reach == pytest.approx(0.30 + 0.6 * 0.70)
    assert low.gain == pytest.approx(2.0**0.4)
    assert low.p_flip == pytest.approx(0.4 * 0.94)
    assert expected_multiplier(high, Horizon.H5) < 0.0 < expected_multiplier(low, Horizon.H5)


@pytest.mark.parametrize(
    ("matches", "expected"),
    [
        ([], 0.0),
        ([1.0, 1.0], 0.0),
        ([1.0, 1.0, 1.0], 3.0 / 7.0),
        ([0.1] * 5, 0.5 / 4.5),
        ([1.0] * 6, 0.6),
        ([1.0] * 40, 0.6),
    ],
)
def test_record_weight_follows_the_rule(matches: list[float], expected: float) -> None:
    assert record_weight(matches, DEFAULT_RECORD_RULE) == pytest.approx(expected)


def test_record_weight_rule_knobs_and_bad_matches() -> None:
    strict = RecordRule(gamma=1.0, min_events=5, k=4.0, cap=0.6)
    assert record_weight([1.0] * 4, strict) == 0.0
    assert record_weight([1.0] * 5, strict) == pytest.approx(5.0 / 9.0)
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        record_weight([1.0, 1.0, 1.5], DEFAULT_RECORD_RULE)


def test_seed_and_run_key_rules() -> None:
    digest = "ab" * 32
    expected = int(hashlib.sha256(f"{digest}:final:10000".encode()).hexdigest()[:15], 16)
    assert world_seed(digest, Stage.FINAL, 10_000) == expected
    assert run_key(["b" * 64, "a" * 64]) == run_key(["a" * 64, "b" * 64])


def _yours() -> WorldSpec:
    return next(s for s in us_iran_conflict_specs() if s.version.version_id == "yours")


def test_world_spec_hash_is_stable_and_ignores_wording_and_bookkeeping() -> None:
    spec = _yours()
    again = WorldSpec.model_validate_json(spec.model_dump_json())
    assert world_spec_hash(again) == world_spec_hash(spec) == spec.input_hash
    event = spec.event.model_copy(update={"question": "Will the Gulf flare up?", "title": "Other"})
    analogue = spec.analogues[0].model_copy(update={"quote": "Other words.", "name": "Other"})
    judgement = spec.judgements[0].model_copy(update={"rationale": "Other reasons."})
    reworded = spec.model_copy(
        update={
            "event": event,
            "version": spec.version.model_copy(update={"name": "Other", "sentence": "Other."}),
            "analogues": [analogue, *spec.analogues[1:]],
            "judgements": [judgement, *spec.judgements[1:]],
            "selection": spec.selection.model_copy(update={"considered": 999}),
            "run_id": "run_other",
            "spec_id": "run_other:yours:s2",
            "input_hash": "",
        }
    )
    assert world_spec_hash(reworded) == spec.input_hash


def _changed_coefficient(spec: WorldSpec) -> WorldSpec:
    target = spec.targets[0]
    coefficients = {**target.sensitivity.coefficients, Channel.EQUITY_RISK: 0.5}
    sensitivity = target.sensitivity.model_copy(update={"coefficients": coefficients})
    targets = [target.model_copy(update={"sensitivity": sensitivity}), *spec.targets[1:]]
    return spec.model_copy(update={"targets": targets})


def _changed_feature(spec: WorldSpec) -> WorldSpec:
    features = {**spec.version.features, "intensity": "wide"}
    return spec.model_copy(
        update={"version": spec.version.model_copy(update={"features": features})}
    )


def _changed_move(spec: WorldSpec) -> WorldSpec:
    move = spec.channel_moves[0]
    shifted = move.model_copy(update={"move": move.move.model_copy(update={"h5": 9.0})})
    return spec.model_copy(update={"channel_moves": [shifted, *spec.channel_moves[1:]]})


@pytest.mark.parametrize(
    "change",
    [
        _changed_coefficient,
        _changed_feature,
        _changed_move,
        lambda s: s.model_copy(update={"record_rule": RecordRule(gamma=0.5)}),
        lambda s: s.model_copy(update={"registry_sha256": "0" * 64}),
        lambda s: s.model_copy(update={"event": s.event.model_copy(update={"actors": ["US"]})}),
    ],
)
def test_world_spec_hash_moves_with_numbers_and_registry(
    change: Callable[[WorldSpec], WorldSpec],
) -> None:
    spec = _yours()
    assert world_spec_hash(change(spec)) != spec.input_hash


def _model_in(annotation: object) -> type[BaseModel] | None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    found = [m for m in map(_model_in, get_args(annotation)) if m is not None]
    return found[0] if found else None


@pytest.mark.parametrize("path", WORLD_SPEC_HASH_EXCLUDED)
def test_every_excluded_world_path_names_a_field(path: str) -> None:
    model: type[BaseModel] | None = WorldSpec
    listed = False
    for part in path.split("."):
        if part == "*":
            assert listed, path
            listed = False
            continue
        assert model is not None, path
        assert part in model.model_fields, path
        annotation = model.model_fields[part].annotation
        listed = get_origin(annotation) is list
        model = _model_in(annotation)


def _spec_json() -> Json:
    data: Json = json.loads(_yours().model_dump_json())
    return data


def _field(data: Json, key: str) -> Json:
    node = data[key]
    assert isinstance(node, dict)
    return node


def _item(data: Json, key: str, index: int) -> Json:
    items = data[key]
    assert isinstance(items, list)
    node = items[index]
    assert isinstance(node, dict)
    return node


def _swap_targets(d: Json) -> None:
    targets = d["targets"]
    assert isinstance(targets, list)
    targets[0], targets[1] = targets[1], targets[0]


def _duplicate_analogue(d: Json) -> None:
    analogues = d["analogues"]
    assert isinstance(analogues, list)
    analogues.insert(1, analogues[0])


def _drop_judgement(d: Json) -> None:
    judgements = d["judgements"]
    assert isinstance(judgements, list)
    judgements.pop()


def _drop_brent(d: Json) -> None:
    event = _item(d, "analogues", 0)
    symbols = event["yardsticks_available"]
    assert isinstance(symbols, list)
    event["yardsticks_available"] = [x for x in symbols if x != "BZ=F"]


def _early_record(d: Json) -> None:
    first = _item(d, "analogues", 0)["first_session"]
    _item(_field(_item(d, "targets", 0), "record"), "entries", 0).update(end_session=first)


SPEC_BREAKS: list[tuple[Callable[[Json], None], str]] = [
    (_swap_targets, "targets must be sorted"),
    (_duplicate_analogue, "analogues must be sorted"),
    (_drop_judgement, "one judgement per channel"),
    (lambda d: _item(d, "judgements", 0).update(rationale="Oil rose 12 percent."), "no digits"),
    (lambda d: _item(d, "analogues", 7).update(first_session="2026-12-07"), "before the as-of"),
    (lambda d: _item(d, "channel_moves", 0).update(end_session="2026-12-08"), "after the as-of"),
    (
        lambda d: _field(_item(d, "targets", 0), "sensitivity").update(window_end="2026-12-07"),
        "as-of",
    ),
    (lambda d: _item(d, "targets", 0).update(record_weight=0.6), "does not follow the record rule"),
    (lambda d: _field(d, "version").update(version_id="other"), "unknown version"),
    (lambda d: d.update(wmap_sha256="0" * 64), "frozen W-MAP"),
    (lambda d: _field(_item(d, "targets", 0), "record").update(market_id="Bad Id"), "pattern"),
    (lambda d: _item(d, "channel_moves", 6).update(symbol="GC=F"), "not a yardstick of oil"),
    (_drop_brent, "available at the event"),
    (lambda d: _field(_item(d, "targets", 5), "record").update(market_id=None), "ring zero"),
    (lambda d: _field(_item(d, "targets", 0), "record").update(market_id="idx_sp500"), "ring zero"),
    (lambda d: _item(_field(d, "selection"), "kept", 0).update(record_weight=0.5), "disagree"),
    (_early_record, "record window must end after"),
    (lambda d: _field(d, "event").update(event_id="wev_bad"), "pattern"),
]


@pytest.mark.parametrize(("breaks", "message"), SPEC_BREAKS)
def test_world_spec_validators_refuse_bad_input(
    breaks: Callable[[Json], None], message: str
) -> None:
    data = _spec_json()
    breaks(data)
    with pytest.raises(ValidationError, match=message):
        WorldSpec.model_validate_json(json.dumps(data))


def _oil_move_on_wti(d: Json) -> None:
    moves = d["channel_moves"]
    assert isinstance(moves, list)
    move = next(m for m in moves if m["channel"] == "oil")
    move["symbol"] = "CL=F"
    analogues = d["analogues"]
    assert isinstance(analogues, list)
    event = next(a for a in analogues if a["event_id"] == move["event_id"])
    symbols = event["yardsticks_available"]
    assert isinstance(symbols, list)
    event["yardsticks_available"] = sorted({*symbols, "CL=F"})


def _yield_row_without_market(d: Json) -> None:
    targets = d["targets"]
    assert isinstance(targets, list)
    row = next(t for t in targets if t["row"]["yardstick_for"] == "rates")
    row["record"]["market_id"] = None


def test_a_move_may_use_any_yardstick_of_its_channel_and_yield_rows_need_no_market() -> None:
    data = _spec_json()
    _oil_move_on_wti(data)
    _yield_row_without_market(data)
    spec = WorldSpec.model_validate_json(json.dumps(data))
    assert any(m.symbol == "CL=F" for m in spec.channel_moves)
    assert any(t.record.market_id is None and t.row.yardstick_for is not None for t in spec.targets)


def test_library_json_has_the_documented_fields_and_round_trips() -> None:
    library = fake_library()
    data = json.loads(library.model_dump_json())
    assert set(data) == {"library_version", "events"}
    assert all(set(row) == LIBRARY_FIELDS for row in data["events"])
    assert EventLibrary.model_validate_json(library.model_dump_json()) == library


def _event_json() -> Json:
    data: Json = json.loads(fake_library().events[0].model_dump_json())
    return data


LIBRARY_BREAKS: list[tuple[Json, str]] = [
    ({"quote": " ".join(["word"] * 26)}, "at most 25 words"),
    ({"features": {"intensity": "huge"}}, "features of armed_conflict"),
    (
        {
            "features": {
                "intensity": "huge",
                "duration": "days",
                "chokepoint": "none",
                "us_role": "none",
            }
        },
        "not allowed",
    ),
    ({"yardsticks_available": ["^GSPC", "BZ=F"]}, "sorted and unique"),
    ({"yardsticks_available": ["BZ=F", "SPY"]}, "not a channel yardstick"),
    ({"source_url": "http://example.org/x"}, "pattern"),
    ({"first_session": "2018-05-12"}, "weekday"),
    ({"region": "gulf"}, "Extra inputs"),
    ({"event_type": "alien_landing"}, "event_type"),
]


@pytest.mark.parametrize(("patch", "message"), LIBRARY_BREAKS)
def test_library_rows_refuse_bad_input(patch: Json, message: str) -> None:
    data = {**_event_json(), **patch}
    with pytest.raises(ValidationError, match=message):
        AnalogueEvent.model_validate_json(json.dumps(data))


def test_library_refuses_unsorted_events() -> None:
    events = list(reversed(fake_library().events))
    with pytest.raises(ValidationError, match="sorted by event id"):
        EventLibrary(library_version="x", events=events)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"actors": ["US", "IR"]}, "actors must be sorted"),
        ({"actors": ["ir", "us"]}, "ISO country codes"),
        (
            {
                "features": {
                    "intensity": "wide",
                    "duration": "weeks",
                    "chokepoint": "threatened",
                    "us_role": "direct",
                }
            },
            "your version",
        ),
    ],
)
def test_world_event_validators_refuse_bad_input(patch: Json, message: str) -> None:
    data = {**json.loads(_yours().event.model_dump_json()), **patch}
    with pytest.raises(ValidationError, match=message):
        WorldEvent.model_validate_json(json.dumps(data))
