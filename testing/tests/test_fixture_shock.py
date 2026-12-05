import pytest

from ripple_app.runs.ids import parse_count, spec_version_of
from ripple_contracts.enums import Onset, ShockClass, Successor
from ripple_contracts.hashing import shock_content_id
from ripple_testing import InMemoryKB
from ripple_testing.app.fixture_shock import apply_overrides, classify, magnitude_of, parse_question
from ripple_testing.app.fixture_spec import priced_in_for


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What if Nvidia's CEO left?", ShockClass.KEY_PERSON_DEPARTURE),
        ("What if the founder of AMD steps down", ShockClass.KEY_PERSON_DEPARTURE),
        ("What if Meta cuts capex by 15%", ShockClass.CUSTOMER_SPEND_CUT),
        ("What if Microsoft slash orders", ShockClass.CUSTOMER_SPEND_CUT),
        ("What if oil hits $120?", None),
        ("What if Microsoft cut prices", None),
    ],
)
def test_classify(question: str, expected: ShockClass | None) -> None:
    assert classify(question) == expected


def test_magnitude() -> None:
    assert magnitude_of("cut spending by 25%") == 0.25
    assert magnitude_of("cut spending") == 0.20
    assert magnitude_of("cut 250 %") == 1.0


def test_parse_key_person() -> None:
    shock = parse_question("What if Nvidia's CEO left?", InMemoryKB())
    assert shock is not None
    assert shock.target_id == "nvda"
    assert shock.title == "What if Nvidia's CEO left?"
    assert [a.key for a in shock.assumptions] == ["onset", "successor"]
    assert shock.assumptions[0].options[1].label == "As planned"


def test_parse_spend_cut_adds_unlisted_size() -> None:
    shock = parse_question("What if Microsoft cut data-center spending by 25%?", InMemoryKB())
    assert shock is not None
    assert shock.magnitude == 0.25
    size = shock.assumptions[0]
    assert size.value == "0.25"
    assert size.options[-1].label == "25%"


def test_parse_rejects_unknown_company() -> None:
    assert parse_question("What if Apple's CEO left?", InMemoryKB()) is None


def test_overrides() -> None:
    kb = InMemoryKB()
    shock = parse_question("What if Microsoft cut spending by 20%?", kb)
    assert shock is not None
    target = kb.get_entity("msft")
    changed = apply_overrides(shock, {"magnitude": "0.30", "onset": "planned"}, target)
    assert changed.magnitude == 0.30
    assert changed.onset == Onset.PLANNED
    assert changed.title == "What if Microsoft cut spending by 30%?"
    assert apply_overrides(shock, {"magnitude": "lots", "x": "y"}, target).magnitude == 0.2
    person = parse_question("What if Nvidia's CEO left?", kb)
    assert person is not None
    outsider = apply_overrides(person, {"successor": "outsider"}, kb.get_entity("nvda"))
    assert outsider.successor == Successor.OUTSIDER
    assert priced_in_for(outsider) < priced_in_for(person)


def test_spec_version_of() -> None:
    assert spec_version_of("run_abc:s3") == 3
    assert spec_version_of("odd") is None
    assert spec_version_of("run_abc:s²") is None
    assert spec_version_of("run_abc:s-1") is None


def test_parse_count_is_ascii_only_and_bounded() -> None:
    assert parse_count("42") == 42
    assert parse_count(" 42 ") is None
    assert parse_count("+42") is None
    assert parse_count(None) is None
    assert parse_count("²") is None
    assert parse_count("-3") is None
    assert parse_count("9" * 19) is None
    assert parse_count(str(2**63)) is None


def test_shock_ids_follow_content() -> None:
    kb = InMemoryKB()
    shock = parse_question("What if Nvidia's CEO left?", kb)
    assert shock is not None
    assert shock.shock_id == shock_content_id(shock)
    assert parse_question("What if Nvidia's CEO left?", kb) == shock
    target = kb.get_entity(shock.target_id)
    forked = apply_overrides(shock, {"onset": "planned"}, target)
    assert forked.shock_id == shock_content_id(forked)
    assert forked.shock_id != shock.shock_id
