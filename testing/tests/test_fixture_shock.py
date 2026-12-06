from ripple_contracts.enums import Onset, ShockClass, Successor
from ripple_contracts.hashing import shock_content_id
from ripple_testing import InMemoryKB
from ripple_testing.app.fixture_shock import apply_overrides, classify, magnitude_of, parse_question
from ripple_testing.app.fixture_spec import priced_in_for


def test_classify_and_magnitude() -> None:
    assert classify("What if Nvidia's CEO left?") == ShockClass.KEY_PERSON_DEPARTURE
    assert classify("What if Microsoft slash orders") == ShockClass.CUSTOMER_SPEND_CUT
    assert classify("What if oil hits $120?") is None
    assert classify("What if Microsoft cut prices") is None
    assert magnitude_of("cut spending by 25%") == 0.25
    assert magnitude_of("cut spending") == 0.20
    assert magnitude_of("cut 250 %") == 1.0


def test_parse_question() -> None:
    kb = InMemoryKB()
    person = parse_question("What if Nvidia's CEO left?", kb)
    assert person is not None
    assert person.target_id == "nvda"
    assert [a.key for a in person.assumptions] == ["onset", "successor"]
    cut = parse_question("What if Microsoft cut data-center spending by 25%?", kb)
    assert cut is not None
    assert cut.magnitude == 0.25
    assert cut.assumptions[0].options[-1].label == "25%"
    assert parse_question("What if Apple's CEO left?", kb) is None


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
