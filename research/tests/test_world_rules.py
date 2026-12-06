import itertools
import re
from pathlib import Path

import pytest

from ripple_contracts.world import FEATURES, EventType, Region, VersionKind
from ripple_engine import contrast_shifts
from ripple_research.world import (
    RefusalReason,
    Shifts,
    WorldRead,
    WorldReading,
    WorldRefusal,
    WorldUnresolved,
    parse_shifts,
    read_world,
    wording_problem,
)
from ripple_research.world.wording import (
    MAX_TITLE_CHARS,
    NOTE_FIRST_EVENT,
    NOTE_IN_PROGRESS,
    NOTE_NO_CONTRAST,
    NOTE_NO_HARM,
    NOTE_NO_HISTORY,
    NOTE_NO_PLACE,
    NOTE_NOT_MODELLED,
    REFUSAL_SENTENCE,
    default_note,
    event_title,
    kind_name,
    option_label,
    version_name,
    version_sentence,
)
from ripple_testing.world_fakes import fake_catalogue
from ripple_testing.world_questions import Expect, QuestionCase, QuestionSet, load_question_set

QUESTION_SET = Path(__file__).with_name("world_questions.json")
EVENT_ID = re.compile(r"^wev_[0-9a-f]{16}$")
PINNED_EVENT_ID = ("us_iran_war", "wev_4c368766ca7a5ae5")
MIN_QUESTIONS = 30
REQUIRED_TAGS = {
    "vague",
    "compound",
    "absurd",
    "refused",
    "already_happened",
    "false_refusal",
    "not_modelled",
}
MANY = (
    "Russia, Ukraine, Poland, Germany, France, Italy, Spain, Japan, China, India, Brazil, "
    "Mexico, Canada and Australia"
)


def _set() -> QuestionSet:
    return load_question_set(QUESTION_SET)


def _shifts() -> Shifts:
    return parse_shifts(contrast_shifts())


def _read(question: str) -> WorldRead:
    return read_world(question, fake_catalogue(), as_of=_set().as_of, shifts=_shifts())


def _observed(result: WorldRead) -> Expect:
    if isinstance(result, WorldRefusal):
        return Expect(kind="refusal", reason=result.reason.value)
    if isinstance(result, WorldUnresolved):
        return Expect(
            kind="unresolved",
            actors=list(result.actors),
            region=result.region.value,
            named_targets=list(result.named_targets),
            notes=list(result.notes),
        )
    event = result.event
    return Expect(
        kind="event",
        event_type=event.event_type.value,
        features=event.features,
        actors=event.actors,
        region=event.region.value,
        named_targets=event.named_targets,
        scope=event.scope_hint.value,
        versions=[v.version_id for v in event.versions],
        notes=list(result.notes),
    )


def _texts(result: WorldRead) -> list[str]:
    if isinstance(result, WorldRefusal):
        return [result.sentence]
    if isinstance(result, WorldUnresolved):
        return list(result.notes)
    event = result.event
    texts = [event.title, *result.notes]
    texts += [t for v in event.versions for t in (v.name, v.sentence)]
    for assumption in event.assumptions:
        if assumption.key != "focus":
            texts += [assumption.label, *(o.label for o in assumption.options)]
    return texts


@pytest.mark.parametrize("case", _set().questions, ids=lambda c: c.id)
def test_question_set_reads_as_expected(case: QuestionCase) -> None:
    result = _read(case.question)
    assert _observed(result) == case.expect
    assert [p for p in map(wording_problem, _texts(result)) if p] == []
    if isinstance(result, WorldReading):
        assert EVENT_ID.fullmatch(result.event.event_id)
        assert result.event.question == case.question
        types = next(a for a in result.event.assumptions if a.key == "event_type")
        assert types.value == result.event.event_type.value
        assert 2 <= len(types.options) <= 3
    if "false_refusal" in case.tags:
        assert not isinstance(result, WorldRefusal)
    if isinstance(result, WorldRefusal):
        assert result.sentence == REFUSAL_SENTENCE[result.reason]


def test_question_set_covers_every_case() -> None:
    cases = _set().questions
    expects = [c.expect for c in cases]
    assert len(cases) >= MIN_QUESTIONS
    assert len({c.id for c in cases}) == len(cases)
    assert {t for c in cases for t in c.tags} >= REQUIRED_TAGS
    event_types = {e.event_type for e in expects if e.kind == "event"}
    assert event_types == {t.value for t in EventType}
    assert {e.reason for e in expects if e.kind == "refusal"} == {r.value for r in RefusalReason}
    notes = {n for e in expects for n in e.notes or []}
    wanted = {NOTE_FIRST_EVENT, NOTE_IN_PROGRESS, NOTE_NO_PLACE, NOTE_NO_HARM, NOTE_NO_HISTORY}
    assert {NOTE_NOT_MODELLED, *NOTE_NO_CONTRAST.values()} | wanted <= notes
    assert any(e.kind == "unresolved" for e in expects)


def test_pinned_question_keeps_its_event_id() -> None:
    case_id, event_id = PINNED_EVENT_ID
    result = _read(_set().case(case_id).question)
    assert isinstance(result, WorldReading)
    assert result.event.event_id == event_id


def test_title_with_many_actors_stays_short() -> None:
    result = _read(f"What if {MANY} go to war?")
    assert isinstance(result, WorldReading)
    assert len(result.event.actors) == 14
    assert result.event.title.endswith(" and 11 others")
    assert len(result.event.title) <= MAX_TITLE_CHARS


def test_reading_is_deterministic() -> None:
    for case in _set().questions:
        assert _read(case.question) == _read(case.question)


def test_every_template_renders_neutral_wording() -> None:
    rendered: list[str] = [*REFUSAL_SENTENCE.values(), NOTE_NO_HISTORY, NOTE_NO_PLACE]
    rendered += [NOTE_FIRST_EVENT, NOTE_IN_PROGRESS, *NOTE_NO_CONTRAST.values()]
    rendered += [NOTE_NOT_MODELLED, NOTE_NO_HARM]
    for event_type, table in FEATURES.items():
        names = list(table)
        for values in itertools.product(*(table[n].values for n in names)):
            features = dict(zip(names, values, strict=True))
            name = version_name(event_type, features)
            rendered += [name, version_sentence(event_type, features)]
            rendered += [kind_name(k, name) for k in VersionKind]
        for feature_name, feature in table.items():
            for value in feature.values:
                rendered.append(default_note(event_type, feature_name, value))
                rendered.append(option_label(event_type, feature_name, value))
        for region in Region:
            rendered.append(event_title(event_type, [], region))
        rendered.append(event_title(event_type, ["Iran", "United States"], Region.GULF))
    assert [p for p in map(wording_problem, rendered) if p] == []


@pytest.mark.parametrize(
    "text",
    [
        "Oil will rise.",
        "Investors should sell airlines.",
        "A good time to buy gold.",
        "The aggressor is to blame.",
        "Markets would rise sharply.",
        "Shorting chips is likely to pay.",
    ],
)
def test_wording_check_flags_banned_words(text: str) -> None:
    assert wording_problem(text) is not None


def test_wording_check_allows_would_tend_to() -> None:
    assert wording_problem("Oil would tend to rise in this version.") is None
