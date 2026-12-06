from collections.abc import Callable
from pathlib import Path

import pytest

from ripple_contracts.errors import ValidationFailed
from ripple_contracts.world import FEATURES, Contrasts, EventType, VersionKind, WorldEvent
from ripple_engine import contrast_shifts
from ripple_research.world import (
    Shifts,
    WorldReading,
    build_versions,
    override_event,
    override_reading,
    parse_shifts,
    read_world,
)
from ripple_research.world.wording import default_note
from ripple_testing.world_fakes import fake_catalogue
from ripple_testing.world_questions import QuestionSet, load_question_set

QUESTION_SET = Path(__file__).with_name("world_questions.json")

type Table = dict[str, dict[str, dict[str, int]]]


def _set() -> QuestionSet:
    return load_question_set(QUESTION_SET)


def _shifts() -> Shifts:
    return parse_shifts(contrast_shifts())


def _read(question: str) -> WorldEvent | None:
    result = read_world(question, fake_catalogue(), as_of=_set().as_of, shifts=_shifts())
    return result.event if isinstance(result, WorldReading) else None


def _events() -> list[WorldEvent]:
    return [e for c in _set().questions if (e := _read(c.question)) is not None]


def _event(question_id: str) -> WorldEvent:
    event = _read(_set().case(question_id).question)
    assert event is not None
    return event


def _values(event: WorldEvent) -> dict[str, str]:
    return {a.key: a.value for a in event.assumptions}


def test_versions_follow_the_contrast_shifts() -> None:
    yours = {
        "intensity": "limited",
        "duration": "weeks",
        "chokepoint": "threatened",
        "us_role": "direct",
    }
    conflict = EventType.ARMED_CONFLICT
    versions, notes = build_versions(conflict, yours, Contrasts.BOTH, _shifts())
    by_kind = {v.kind: v.features for v in versions}
    assert notes == []
    assert by_kind[VersionKind.YOURS] == yours
    assert by_kind[VersionKind.ESCALATION] == {
        **yours,
        "intensity": "sustained",
        "duration": "months",
        "chokepoint": "closed",
    }
    assert by_kind[VersionKind.DE_ESCALATION] == {**yours, "duration": "days", "chokepoint": "none"}
    assert [v.version_id for v in versions] == ["de_escalation", "escalation", "yours"]
    only, _ = build_versions(conflict, yours, Contrasts.NONE, _shifts())
    assert [v.kind for v in only] == [VersionKind.YOURS]
    severe = {"intensity": "wide", "duration": "months", "chokepoint": "closed", "us_role": "none"}
    capped, capped_notes = build_versions(conflict, severe, Contrasts.ESCALATION, _shifts())
    assert [v.kind for v in capped] == [VersionKind.YOURS]
    assert len(capped_notes) == 1
    tariff = {"level": "medium", "breadth": "sectoral", "partners": "one", "retaliation": "limited"}
    stepped, _ = build_versions(EventType.TARIFF, tariff, Contrasts.ESCALATION, _shifts())
    escalation = next(v.features for v in stepped if v.kind is VersionKind.ESCALATION)
    assert escalation == {
        "level": "high",
        "breadth": "broad",
        "partners": "several",
        "retaliation": "broad",
    }


def test_every_read_event_survives_its_own_assumptions() -> None:
    for event in _events():
        assert override_event(event, _values(event), _shifts()) == event


def test_feature_and_contrast_overrides_round_trip() -> None:
    for event in _events():
        table = FEATURES[event.event_type]
        for name, feature in table.items():
            for value in feature.values:
                changed = override_event(event, {name: value}, _shifts())
                assert changed.features[name] == value
                yours = next(v for v in changed.versions if v.kind is VersionKind.YOURS)
                assert yours.features == changed.features
                assert (changed == event) == (value == event.features[name])
                back = override_event(changed, {name: event.features[name]}, _shifts())
                assert back == event
        for contrasts in Contrasts:
            changed = override_event(event, {"contrasts": contrasts.value}, _shifts())
            assert (changed == event) == (contrasts is Contrasts.BOTH)
            back = override_event(changed, {"contrasts": Contrasts.BOTH.value}, _shifts())
            assert back == event


def _switch_cases() -> list[tuple[str, WorldEvent, EventType]]:
    cases = []
    for case in _set().questions:
        event = _read(case.question)
        if event is None:
            continue
        options = next(a for a in event.assumptions if a.key == "event_type").options
        cases += [(f"{case.id}-{o.value}", event, EventType(o.value)) for o in options]
    return cases


SWITCHES = _switch_cases()


@pytest.mark.parametrize(
    ("event", "new_type"), [c[1:] for c in SWITCHES], ids=[c[0] for c in SWITCHES]
)
def test_type_switch_keeps_valid_shared_features_and_defaults_the_rest(
    event: WorldEvent, new_type: EventType
) -> None:
    echoed = {**_values(event), "event_type": new_type.value}
    reading = override_reading(event, echoed, _shifts())
    switched = reading.event
    expected: dict[str, str] = {}
    notes: list[str] = []
    for name, feature in FEATURES[new_type].items():
        kept = event.features.get(name)
        expected[name] = kept if kept in feature.values else feature.default
        if kept not in feature.values:
            notes.append(default_note(new_type, name, feature.default))
    assert switched.event_type is new_type
    assert switched.features == expected
    assert list(reading.notes[: len(notes)]) == notes
    yours = next(v for v in switched.versions if v.kind is VersionKind.YOURS)
    assert yours.features == switched.features
    assert (switched.question, switched.actors) == (event.question, event.actors)
    assert override_event(switched, _values(event), _shifts()) == event


@pytest.mark.parametrize(
    "overrides",
    [
        {"intensity": "enormous"},
        {"target": "military"},
        {"colour": "blue"},
        {"event_type": EventType.TARIFF.value},
        {"scope": "everything"},
        {"focus": "idx_sp500"},
    ],
)
def test_overrides_outside_the_offered_options_are_refused(overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationFailed):
        override_event(_event("us_iran_war"), overrides, _shifts())


def _table() -> Table:
    shifts = contrast_shifts().items()
    return {t.value: {k.value: dict(v) for k, v in kinds.items()} for t, kinds in shifts}


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.pop("tariff"), "missing"),
        (lambda d: d["tariff"].pop("de_escalation"), "exactly escalation"),
        (lambda d: d["tariff"]["escalation"].update({"intensity": 1}), "unknown features"),
        (lambda d: d["tariff"]["escalation"].update({"level": -1}), "wrong way"),
        (lambda d: d["tariff"]["de_escalation"].update({"level": 1}), "wrong way"),
        (lambda d: d["tariff"]["escalation"].update({"level": 0}), "wrong way"),
    ],
)
def test_bad_shift_tables_are_refused(mutate: Callable[[Table], object], match: str) -> None:
    data = _table()
    mutate(data)
    with pytest.raises(ValueError, match=match):
        parse_shifts(data)
