from datetime import date

import pytest

from ripple_contracts.enums import ClaimUnit, EdgeType, SourceTier, VerifierResult
from ripple_contracts.models import Entity, FilingMeta
from ripple_research.text.sentences import narrow_bounds, sentence_bounds
from ripple_research.verify.filing import EXHIBIT, NO_META, NOT_ANNUAL, cover_end, fiscal_end
from ripple_research.verify.quotes import (
    CUT_NUMBER,
    NOT_EDGE,
    NOT_FILING,
    ClaimCheck,
    Verification,
    verify_claim,
)
from ripple_research.verify.tie import (
    CALENDAR,
    DISQUALIFIED,
    FUTURE,
    PERIOD_MISSING,
    RANGE,
    RUN_TOGETHER,
    YEAR_END,
)
from ripple_testing.research import annual_meta, research_kb

UNIVERSE = research_kb().list_entities()
BY_ID = {e.entity_id: e for e in UNIVERSE}
MSFT, ANET, NVDA = BY_ID["msft"], BY_ID["anet"], BY_ID["nvda"]
ANNUAL = annual_meta(ANET.cik)
PAD = "Arista Networks designs switches for cloud networks. "
SIMPLE = "Sales to Microsoft accounted for 19% of total revenue in fiscal 2025."
TAIL = "Customer A accounted for 26% of our total revenue in fiscal 2025."


def check(
    text: str,
    value: float | None,
    period: str | None = None,
    quote: str | None = None,
    entities: tuple[Entity, ...] = (MSFT, ANET),
    meta: FilingMeta | None = ANNUAL,
    tier: SourceTier = SourceTier.FILING,
) -> Verification:
    found = ClaimCheck(
        quote=quote or text,
        value=value,
        unit=ClaimUnit.FRACTION,
        period=period,
        resolved_ids=frozenset(e.entity_id for e in entities),
        slot_entities=entities,
        universe=UNIVERSE,
        tier=tier,
        meta=meta,
        edge_type=EdgeType.SUPPLIER,
    )
    return verify_claim(PAD + text, found, {"anet"})


@pytest.mark.parametrize(
    "before",
    [
        "We license software from Microsoft Corp. ",
        "We partner with Microsoft and Acme Inc. ",
        "We sell to Microsoft in the U.S. ",
        "Our customers include Microsoft, Meta, etc. ",
        "(We sell to Microsoft.) ",
        'We call it "the Microsoft program." ',
        "Microsoft Agreement\n",
        "We sell to Microsoft.",
        "Microsoft is our No. 1 partner. ",
        "Customers:\n\u2022 Microsoft\n\u2022 ",
        "Microsoft: ",
        "Our director J. Microsoft. ",
        "We sell to Microsoft\u2026 ",
        "We sell to Microsoft... ",
        "Item 1A. Risk Factors Microsoft ",
    ],
)
def test_the_name_must_be_in_the_narrowest_sentence(before: str) -> None:
    assert check(before + TAIL, 0.26, quote=TAIL).result == VerifierResult.FAILED


def test_disqualifiers_are_read_in_the_widest_sentence() -> None:
    text = "Excluding Microsoft Corp. Microsoft accounted for 26% of our revenue in fiscal 2025."
    assert check(text, 0.26, quote=text[26:]).reason == DISQUALIFIED
    decimal = "Microsoft sales in the U.S. 1.5% of revenue came from Customer A in fiscal 2025."
    assert check(decimal, 0.015, quote=decimal[28:]).result == VerifierResult.FAILED


def test_sentence_helpers() -> None:
    text = "Sales to Apple Inc. were large. Then U.S. sales grew; others fell.\n\nNew part"
    assert text[slice(*sentence_bounds(text, text.index("large")))] == (
        "Sales to Apple Inc. were large."
    )
    assert (
        text[slice(*narrow_bounds(text, text.index("large")))] == "Sales to Apple Inc. were large"
    )
    assert text[slice(*narrow_bounds(text, text.index("sales")))] == "S. sales grew"
    assert text[slice(*narrow_bounds(text, text.index("others")))] == " others fell"
    assert narrow_bounds("A.B c", 2) == (2, 5)


@pytest.mark.parametrize(
    "sentence",
    [
        "In calendar year 2025, Microsoft accounted for 26% of our revenue.",
        "Microsoft has accounted for 26% of our cumulative revenue since 2015.",
        "Microsoft accounted for 26% of revenue for the thirteen weeks ended April 27, 2025.",
        "Microsoft accounted for 26% of revenue for the 13 weeks ended April 27, 2025.",
        "Microsoft accounted for 26% of revenue year to date in fiscal 2025.",
        "Microsoft accounted for 26% of revenue during the period ended April 27, 2025.",
        "Since inception through 2025, Microsoft accounted for 26% of revenue.",
        "Microsoft accounted for 26% of revenue in the fourth quarter of fiscal 2025.",
        "Microsoft accounted for 26% of revenue during the holiday season of 2025.",
        "Last year, Microsoft accounted for 26% of our revenue.",
        "A year earlier, Microsoft accounted for 26% of our revenue.",
        "Microsoft, a customer since 2010, accounted for 26% of our revenue.",
        "Since our IPO in 2014, Microsoft has accounted for 26% of our revenue.",
        "Microsoft accounted for 26% of revenue in the prior year.",
        "Microsoft accounted for 26% of revenue, up from 20% in fiscal 2024.",
    ],
)
def test_periods_outside_the_closed_list_fail(sentence: str) -> None:
    assert check(sentence, 0.26).result == VerifierResult.FAILED


def test_the_period_follows_the_phrase_then_the_report_then_the_cover() -> None:
    plain = "Microsoft accounted for 26% of our revenue."
    assert check(plain, 0.26).period == "FY2025"
    assert check(plain, 0.26, meta=annual_meta(ANET.cik, None)).reason == PERIOD_MISSING
    cover = "FORM 10-K For the fiscal year ended December 31, 2024. " + plain
    no_report = annual_meta(ANET.cik, None)
    assert check(cover, 0.26, quote=plain, meta=no_report).period == "FY2024"
    assert cover_end("x" * 3_000 + cover) is None
    assert cover_end("for the fiscal year ended February 30, 2024") is None
    assert fiscal_end(None, cover) == date(2024, 12, 31)


@pytest.mark.parametrize(
    ("sentence", "value", "meta", "reason"),
    [
        ("Microsoft accounted for 26% of our revenue in fiscal 2026.", 0.26, ANNUAL, FUTURE),
        (
            "Microsoft accounted for 26% of revenue for the year ended January 26, 2025.",
            0.26,
            ANNUAL,
            YEAR_END,
        ),
        (
            "Microsoft accounted for 26% of our revenue in 2025.",
            0.26,
            annual_meta(ANET.cik, date(2025, 6, 30)),
            CALENDAR,
        ),
        (
            "We expect Microsoft to account for 30% of revenue in fiscal 2026.",
            0.30,
            ANNUAL,
            DISQUALIFIED,
        ),
        ("Microsoft accounted for 15% to 20% of our revenue in fiscal 2025.", 0.20, ANNUAL, RANGE),
    ],
)
def test_future_calendar_and_foreign_year_ends_fail(
    sentence: str, value: float, meta: FilingMeta, reason: str
) -> None:
    found = check(sentence, value, meta=meta)
    assert (found.result, found.reason) == (VerifierResult.FAILED, reason)


def test_year_end_dates_within_a_week_match() -> None:
    nvidia = annual_meta(ANET.cik, date(2025, 1, 26))
    sentence = "Microsoft accounted for 26% of revenue for the year ended January 28, 2024."
    assert check(sentence, 0.26, meta=nvidia).period == "FY2024"
    wrap = annual_meta(ANET.cik, date(2025, 1, 2))
    december = "Microsoft accounted for 26% of revenue for the year ended December 29, 2024."
    assert check(december, 0.26, meta=wrap).period == "FY2024"


@pytest.mark.parametrize(
    ("meta", "reason"),
    [
        (None, NO_META),
        (annual_meta(ANET.cik, form="10-Q"), NOT_ANNUAL),
        (annual_meta(ANET.cik, form="S-4"), NOT_ANNUAL),
        (annual_meta(ANET.cik, form="8-K"), NOT_ANNUAL),
        (annual_meta(ANET.cik, document_type="EX-99.1"), EXHIBIT),
        (annual_meta(MSFT.cik), "the filing's registrant is not Arista"),
        (annual_meta(None), "the filing's registrant is not Arista"),
    ],
)
def test_values_need_the_owners_annual_report(meta: FilingMeta | None, reason: str) -> None:
    found = check(SIMPLE, 0.19, meta=meta)
    assert (found.result, found.reason) == (VerifierResult.FAILED, reason)
    assert found.value_span is not None


def test_annual_amendments_and_foreign_forms_pass() -> None:
    for form in ("10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"):
        assert check(SIMPLE, 0.19, meta=annual_meta(ANET.cik, form=form)).period == "FY2025"


def test_tier_edge_and_partial_rules() -> None:
    assert check(SIMPLE, 0.19, tier=SourceTier.COMPANY_IR).reason == NOT_FILING
    assert check(SIMPLE, 0.19, entities=(MSFT,)).reason == NOT_EDGE
    assert check(SIMPLE, None, tier=SourceTier.COMPANY_IR).result == VerifierResult.PARTIAL


@pytest.mark.parametrize(
    ("document", "quote", "value"),
    [
        (
            "Microsoft's share moved -12% of total revenue in fiscal 2025.",
            "12% of total revenue in fiscal 2025.",
            0.12,
        ),
        (
            "Microsoft's share moved \u221212% of total revenue in fiscal 2025.",
            "12% of total revenue in fiscal 2025.",
            0.12,
        ),
        (
            "Microsoft's share moved - 12% of total revenue in fiscal 2025.",
            "12% of total revenue in fiscal 2025.",
            0.12,
        ),
        (
            "Microsoft accounted for 1/2% of revenue in fiscal 2025 per note 2.",
            "2% of revenue in fiscal 2025 per note",
            0.02,
        ),
        (
            "Microsoft accounted for 1\u20442% of revenue in fiscal 2025 per note 2.",
            "2% of revenue in fiscal 2025 per note",
            0.02,
        ),
    ],
)
def test_signs_and_slashes_belong_to_the_number(document: str, quote: str, value: float) -> None:
    found = check(document, value, quote=quote)
    assert (found.result, found.reason) == (VerifierResult.FAILED, CUT_NUMBER)


def test_numbers_run_together_fail() -> None:
    found = check(
        "Microsoft accounted for 2 1% of revenue in fiscal 2025.",
        0.01,
        quote="1% of revenue in fiscal 2025.",
    )
    assert (found.result, found.reason) == (VerifierResult.FAILED, RUN_TOGETHER)
    assert found.value_span is not None
