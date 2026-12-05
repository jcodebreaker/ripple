import pytest
from hypothesis import given
from hypothesis import strategies as st

from ripple_contracts.enums import ClaimUnit, EdgeType, VerifierResult
from ripple_research.text.numbers import (
    claimed_year,
    cuts_a_number,
    has_fraction_character,
    parse_numbers,
    year_mentions,
)
from ripple_research.verify.quotes import CUT_NUMBER, ClaimCheck, locate_quote, verify_claim
from ripple_testing import InMemoryKB
from ripple_testing.research import annual_meta

ENTITIES = {e.entity_id: e for e in InMemoryKB().list_entities()}
MSFT = ENTITIES["msft"]
ANET = ENTITIES["anet"].model_copy(update={"cik": "0001596532"})
ANNUAL = annual_meta(ANET.cik)
PAD = "Arista Networks sells switches. " * 3


def values(quote: str) -> list[tuple[ClaimUnit, float]]:
    return [(n.unit, round(n.value, 9)) for n in parse_numbers(quote)]


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("represented 20% of revenue", [(ClaimUnit.FRACTION, 0.2)]),
        ("represented 20 per cent of revenue", [(ClaimUnit.FRACTION, 0.2)]),
        ("declined -12% year", [(ClaimUnit.FRACTION, -0.12)]),
        ("declined \u221212% year", [(ClaimUnit.FRACTION, -0.12)]),
        ("sales of $1.2 billion", [(ClaimUnit.USD, 1.2e9)]),
        ("1,234,567 units", [(ClaimUnit.COUNT, 1234567.0)]),
        ("ratio 12,34% x", []),
        ("in FY2025 represented 19% of sales", [(ClaimUnit.FRACTION, 0.19)]),
        ("for the years ended 2024, 2023 and 2022", []),
        ("1.234 percent of revenue", [(ClaimUnit.FRACTION, 0.01234)]),
        ("version 1.2.3 shipped", []),
    ],
)
def test_parse_numbers(quote: str, expected: list[tuple[ClaimUnit, float]]) -> None:
    assert values(quote) == expected


def test_years_and_fractions() -> None:
    assert [y.year for y in year_mentions("fiscal 2024, FY25 and FY 2023")] == [2024, 2025, 2023]
    assert claimed_year("FY2025") == 2025
    assert claimed_year("fiscal year 26") == 2026
    assert claimed_year("fiscal '24") == 2024
    assert claimed_year("the 2026 plan") == 2026
    assert claimed_year(None) is None
    assert has_fraction_character("accounted for \u00bd% of revenue")
    assert has_fraction_character("about 1\u20442 of it")
    assert not has_fraction_character("about 1/2 of it")


@pytest.mark.parametrize(
    ("text", "span", "cut"),
    [
        ("was 21% of", (5, 10), True),
        ("was 12.5% of", (6, 12), True),
        ("was 0.5% of", (6, 11), True),
        ("was 21% of", (4, 10), False),
        ("total 1,250 units", (8, 17), True),
        ("year 2024, 2023", (4, 10), False),
        ("value 20.", (6, 9), False),
    ],
)
def test_cuts_a_number(text: str, span: tuple[int, int], cut: bool) -> None:
    assert cuts_a_number(text, span) is cut


@pytest.mark.parametrize(
    ("document", "quote", "value"),
    [
        (
            "Microsoft accounted for 21% of our total revenue in fiscal 2025.",
            "1% of our total revenue in fiscal 2025",
            0.01,
        ),
        (
            "Microsoft accounted for 12.5% of our total revenue in fiscal 2025.",
            "2.5% of our total revenue in fiscal 2025",
            0.025,
        ),
        (
            "Microsoft accounted for 0.5% of our total revenue in fiscal 2025.",
            "5% of our total revenue in fiscal 2025",
            0.05,
        ),
    ],
)
def test_truncated_numbers_fail(document: str, quote: str, value: float) -> None:
    check = ClaimCheck(
        quote,
        value,
        ClaimUnit.FRACTION,
        None,
        frozenset({"msft", "anet"}),
        (MSFT, ANET),
        edge_type=EdgeType.SUPPLIER,
    )
    verification = verify_claim(PAD + document, check, {"anet"})
    assert verification.result == VerifierResult.FAILED
    assert verification.reason == CUT_NUMBER


NUMBERS = st.from_regex(r"[1-9][0-9]{0,2}(\.[0-9]{1,2})?", fullmatch=True)


@given(number=NUMBERS, cut=st.integers(min_value=1, max_value=5), side=st.booleans())
def test_quotes_never_start_or_end_inside_a_number(number: str, cut: int, side: bool) -> None:
    sentence = (
        f"Microsoft accounted for {number}% of our total revenue in fiscal 2025, Arista said."
    )
    start = sentence.index(number)
    end = start + len(number)
    if cut >= len(number):
        return
    span = (start + cut, len(sentence) - 12) if side else (start - 16, end - cut)
    quote = sentence[span[0] : span[1]]
    if len(quote.strip()) < 20:
        return
    located = locate_quote(PAD + sentence, quote)
    assert located.reason == CUT_NUMBER


@given(number=NUMBERS)
def test_whole_numbers_verify_with_the_parsed_value(number: str) -> None:
    sentence = f"Microsoft accounted for {number}% of our total revenue in fiscal 2025."
    quote = sentence[: sentence.index("in fiscal")].strip()
    claimed = float(number) / 100 + 0.0001
    ids = frozenset({"msft", "anet"})
    check = ClaimCheck(
        quote,
        claimed,
        ClaimUnit.FRACTION,
        None,
        ids,
        (MSFT, ANET),
        meta=ANNUAL,
        edge_type=EdgeType.SUPPLIER,
    )
    verification = verify_claim(PAD + sentence, check, {"anet"})
    assert verification.result == VerifierResult.EXACT
    assert verification.value == pytest.approx(float(number) / 100, abs=1e-12)


@given(
    digits=st.integers(min_value=10, max_value=99), position=st.integers(min_value=0, max_value=1)
)
def test_one_altered_digit_fails(digits: int, position: int) -> None:
    text = f"Microsoft and Arista. Sales to Microsoft were {digits}% of our total revenue in 2025."
    original = f"Sales to Microsoft were {digits}% of our total revenue"
    chars = list(str(digits))
    chars[position] = str((int(chars[position]) + 1) % 10)
    altered = original.replace(f"{digits}%", "".join(chars) + "%")
    ids = frozenset({"msft", "anet"})
    bad = ClaimCheck(
        altered,
        int("".join(chars)) / 100,
        ClaimUnit.FRACTION,
        None,
        ids,
        (MSFT, ANET),
        meta=ANNUAL,
        edge_type=EdgeType.SUPPLIER,
    )
    assert verify_claim(text, bad, {"anet"}).result == VerifierResult.FAILED
    good = ClaimCheck(
        original,
        digits / 100,
        ClaimUnit.FRACTION,
        None,
        ids,
        (MSFT, ANET),
        meta=ANNUAL,
        edge_type=EdgeType.SUPPLIER,
    )
    assert verify_claim(text, good, {"anet"}).result == VerifierResult.EXACT
