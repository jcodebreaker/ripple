from datetime import date

import pytest

from ripple_contracts.enums import ClaimUnit, EdgeType, VerifierResult
from ripple_contracts.models import Entity, FilingMeta
from ripple_research.text.grammar import OWNER_LISTED, REPEATED, Token, skeleton, token_keys
from ripple_research.verify.quotes import ClaimCheck, Verification, verify_claim
from ripple_research.verify.tie import CALENDAR, YEAR_END, Reading, fiscal_label, tied_year
from ripple_testing.research import annual_meta, research_kb

UNIVERSE = research_kb().list_entities()
BY_ID = {e.entity_id: e for e in UNIVERSE}
MSFT, ANET, NVDA, SAMSUNG = BY_ID["msft"], BY_ID["anet"], BY_ID["nvda"], BY_ID["samsung"]
AMZN = MSFT.model_copy(
    update={
        "entity_id": "amzn",
        "name": "Amazon.com, Inc.",
        "short_name": "Amazon",
        "ticker": "AMZN",
        "cik": "0001018724",
        "aliases": ["Amazon.com", "Amazon Web Services", "AWS"],
    }
)
PAD = "Arista Networks designs switches for cloud networks. "
NV_END = date(2025, 1, 26)
SHARE = "Microsoft accounted for 26% of our revenue in fiscal 2025."
UNSET = object()


def verdict(
    sentence: str,
    value: float,
    period: str | None = "FY2025",
    pair: tuple[Entity, Entity] = (MSFT, ANET),
    end: date | None = date(2025, 12, 31),
    meta: FilingMeta | object | None = UNSET,
) -> Verification:
    found = annual_meta(pair[1].cik, end) if meta is UNSET else meta
    check = ClaimCheck(
        quote=sentence,
        value=value,
        unit=ClaimUnit.FRACTION,
        period=period,
        resolved_ids=frozenset(e.entity_id for e in pair),
        slot_entities=pair,
        universe=[*UNIVERSE, AMZN],
        meta=found if isinstance(found, FilingMeta) else None,
        edge_type=EdgeType.SUPPLIER,
    )
    return verify_claim(PAD + sentence, check, {pair[1].entity_id})


def accepted(found: Verification) -> bool:
    return found.result != VerifierResult.FAILED


@pytest.mark.parametrize(
    ("sentence", "value"),
    [
        (
            "Microsoft and \uff20e0\uff20 accounted for 26% and 15% of our revenue in fiscal 2025, "
            "respectively.",
            0.15,
        ),
        ("\uff20e9\uff20 accounted for 26% of our revenue in fiscal 2025.", 0.26),
        (
            "Microsoft and \ufe6be0\ufe6b accounted for 26% and 15% of our revenue in fiscal 2025, "
            "respectively.",
            0.15,
        ),
        (
            "Microsoft and \uff20e9\uff20 accounted for 26% and 15% of our revenue in fiscal 2025, "
            "respectively.",
            0.15,
        ),
        ("Microsoft's Azure accounted for 26% of our revenue in fiscal 2025.", 0.26),
        ("Our end customer Microsoft accounted for 26% of our revenue in fiscal 2025.", 0.26),
        ("Microsoft, our end customer, accounted for 26% of our revenue in fiscal 2025.", 0.26),
        (
            "Our largest end customer, Microsoft, accounted for 26% of our revenue in fiscal 2025.",
            0.26,
        ),
        ("Microsoft and/or Meta accounted for 26% and 15% of revenue, respectively.", 0.26),
        ("Arista and Microsoft accounted for 26% and 15% of revenue, respectively.", 0.15),
        (
            "Microsoft accounted for 26% and 20% of revenue in fiscal 2025 and 2025, respectively.",
            0.20,
        ),
        (
            "Microsoft and Meta accounted for 26% and 15% of revenue in fiscal 2025 and 2024, "
            "respectively.",
            0.26,
        ),
        ("In fiscal 2025, Microsoft accounted for 26% of our revenue in fiscal 2024.", 0.26),
    ],
)
def test_forged_placeholders_descriptors_and_bad_lists_fail(sentence: str, value: float) -> None:
    assert not accepted(verdict(sentence, value, None))


@pytest.mark.parametrize(
    ("sentence", "value", "period"),
    [
        ("Microsoft Azure accounted for 26% of our revenue in fiscal 2025.", 0.26, "FY2025"),
        (
            "For example, our largest customer Microsoft accounted for 26% of our revenue in "
            "fiscal 2025.",
            0.26,
            "FY2025",
        ),
        (
            "Microsoft accounted for 26% and 20% of revenue in fiscal 2024 and 2025, respectively.",
            0.20,
            "FY2025",
        ),
        (
            "Microsoft and Meta accounted for 26% and 15% of revenue, respectively, in "
            "fiscal 2025.",
            0.26,
            "FY2025",
        ),
        (
            "In fiscal 2025, Microsoft and Meta accounted for 26% and 15% of revenue, "
            "respectively.",
            0.26,
            "FY2025",
        ),
        ("Microsoft accounted for 26% of our revenue in fiscal year 2025.", 0.26, "FY2025"),
    ],
)
def test_template_controls_still_pass(sentence: str, value: float, period: str) -> None:
    assert verdict(sentence, value, None).period == period


@pytest.mark.parametrize("value", [0.12, 0.15])
def test_one_company_listed_twice_is_refused(value: float) -> None:
    sentence = (
        "Amazon.com and Amazon Web Services accounted for 12% and 15% of our revenue in "
        "fiscal 2025, respectively."
    )
    assert verdict(sentence, value, None, (AMZN, ANET)).reason == REPEATED


def test_the_filer_in_a_respectively_list_is_refused() -> None:
    sentence = "Arista and Microsoft accounted for 26% and 15% of revenue, respectively."
    assert verdict(sentence, 0.15, None).reason == OWNER_LISTED


def test_placeholder_keys_are_bounds_checked() -> None:
    ordered = [Token("e", "msft", (0, 9)), Token("n", "0", (20, 23))]
    assert token_keys("@e0@ and @n1@", "e", ordered) == ["msft"]
    assert token_keys("@e9@", "e", ordered) is None
    assert token_keys("@e1@", "e", ordered) is None
    assert skeleton("abc", [Token("e", "x", (0, 2)), Token("n", "0", (1, 3))]) == ""
    assert "@" not in skeleton("\uff20e0\uff20 \ufe6be0\ufe6b", [])


@pytest.mark.parametrize(
    ("sentence", "period", "end", "tied"),
    [
        ("for the year ended 2024", "FY2024", NV_END, None),
        ("for the fiscal year ended 2024", None, NV_END, "FY2024"),
        ("for the year ended February 1, 2025", None, NV_END, "FY2025"),
        ("for the year ended February 3, 2025", None, NV_END, None),
        ("in fiscal 2026", "FY2026", NV_END, None),
        ("in 2024", None, NV_END, None),
        ("for the year ended December 31, 2024", None, NV_END, None),
        ("in 2025", None, date(2026, 1, 1), None),
        ("for the year ended 2025", None, date(2025, 12, 31), "FY2025"),
        ("for the year ended December 28, 2025", None, date(2026, 1, 3), "FY2025"),
        ("for the fiscal year ended 2026", None, date(2026, 1, 3), "FY2025"),
    ],
)
def test_periods_follow_the_fiscal_year_end(
    sentence: str, period: str | None, end: date, tied: str | None
) -> None:
    text = f"Microsoft accounted for 26% of our revenue {sentence}."
    found = verdict(text, 0.26, period, (MSFT, NVDA), end)
    assert found.period == tied


def test_an_early_january_year_end_belongs_to_the_year_before() -> None:
    assert fiscal_label(date(2026, 1, 3)) == 2025
    assert fiscal_label(date(2025, 1, 26)) == 2025
    plain = verdict("Microsoft accounted for 26% of our revenue.", 0.26, None, end=date(2026, 1, 3))
    assert plain.period == "FY2025"
    assert tied_year(None, date(2026, 1, 3)) == Reading(2025, None)


def test_day_less_year_ended_is_a_calendar_year() -> None:
    found = verdict(
        "Microsoft accounted for 26% of our revenue for the year ended 2024.",
        0.26,
        None,
        (MSFT, NVDA),
        NV_END,
    )
    assert found.reason == CALENDAR
    wrong = verdict(
        "Microsoft accounted for 26% of our revenue for the year ended February 30, 2025.",
        0.26,
        None,
        (MSFT, NVDA),
        NV_END,
    )
    assert wrong.reason == YEAR_END


@pytest.mark.parametrize(
    ("meta", "pair", "passes"),
    [
        (None, (MSFT, ANET), False),
        (annual_meta(ANET.cik, form="10-Q"), (MSFT, ANET), False),
        (annual_meta(ANET.cik, document_type="EX-13"), (MSFT, ANET), False),
        (annual_meta(MSFT.cik), (MSFT, ANET), False),
        (annual_meta(ANET.cik, form="10-K405"), (MSFT, ANET), False),
        (annual_meta(ANET.cik, form="10-KT"), (MSFT, ANET), False),
        (annual_meta(None, form="20-F"), (MSFT, SAMSUNG), False),
        (annual_meta(ANET.cik, form="10-k"), (MSFT, ANET), True),
        (annual_meta("1596532"), (MSFT, ANET), True),
        (annual_meta(" 0001596532 "), (MSFT, ANET), True),
        (annual_meta(ANET.cik, None), (MSFT, ANET), False),
    ],
)
def test_only_the_owner_annual_report_supplies_values(
    meta: FilingMeta | None, pair: tuple[Entity, Entity], passes: bool
) -> None:
    assert accepted(verdict(SHARE, 0.26, None, pair, meta=meta)) == passes


def test_a_cover_phrase_supplies_the_missing_period() -> None:
    meta = annual_meta(ANET.cik, None)
    quote = "Microsoft accounted for 26% of our revenue."
    assert not accepted(verdict(quote, 0.26, None, meta=meta))
    cover = "FORM 10-K For the fiscal year ended December 31, 2024. "
    check = ClaimCheck(
        quote,
        0.26,
        ClaimUnit.FRACTION,
        None,
        frozenset({"msft", "anet"}),
        (MSFT, ANET),
        UNIVERSE,
        meta=meta,
        edge_type=EdgeType.SUPPLIER,
    )
    assert verify_claim(PAD + cover + quote, check, {"anet"}).period == "FY2024"
