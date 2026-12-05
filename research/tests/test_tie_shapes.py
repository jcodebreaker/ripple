import pytest

from ripple_contracts.enums import ClaimUnit, EdgeType, SourceTier, VerifierResult
from ripple_contracts.models import Entity, FilingMeta
from ripple_research.text.grammar import NOT_TEMPLATE, OTHER_COMPANY, WRONG_PAIRING
from ripple_research.verify.quotes import ClaimCheck, Verification, verify_claim
from ripple_research.verify.tie import AMBIGUOUS, PERIOD_FORM, PERIOD_MISMATCH
from ripple_testing.research import annual_meta, research_kb

UNIVERSE = research_kb().list_entities()
BY_ID = {e.entity_id: e for e in UNIVERSE}
MSFT, ANET, META = BY_ID["msft"], BY_ID["anet"], BY_ID["meta"]
ANNUAL = annual_meta(ANET.cik)
PAD = "Arista Networks designs switches for cloud networks. "
FIXTURE_LIKE = (
    "For example, sales to our largest customer Microsoft represented 20%, 18% "
    "and 16% of our total revenue for the years ended 2024, 2023 and 2022 respectively."
)
RESPECTIVE_NAMES = (
    "Microsoft and Meta Platforms accounted for 26% and 15% of our "
    "revenue in fiscal 2025, respectively."
)
RESPECTIVE_YEARS = (
    "Sales to Microsoft represented 26%, 20% and 18% of our total revenue "
    "for fiscal 2025, 2024 and 2023, respectively."
)


def check(
    sentence: str,
    value: float | None,
    period: str | None = None,
    quote: str | None = None,
    entities: tuple[Entity, ...] = (MSFT, ANET),
    meta: FilingMeta | None = ANNUAL,
    tier: SourceTier = SourceTier.FILING,
) -> Verification:
    found = ClaimCheck(
        quote=quote or sentence,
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
    return verify_claim(PAD + sentence, found, {"anet"})


@pytest.mark.parametrize(
    ("sentence", "value", "period", "entities", "tied"),
    [
        (
            "Microsoft, our largest customer, accounted for 26% of our total revenue in "
            "fiscal 2025.",
            0.26,
            None,
            (MSFT, ANET),
            "FY2025",
        ),
        (
            "Sales to Microsoft represented approximately 26% of our net revenue for the "
            "year ended December 31, 2025.",
            0.26,
            None,
            (MSFT, ANET),
            "FY2025",
        ),
        (
            "Revenue from Microsoft was 26% of total revenue in fiscal 2025.",
            0.26,
            "FY2025",
            (MSFT, ANET),
            "FY2025",
        ),
        (
            "In fiscal 2025, sales to Microsoft comprised 26% of consolidated net sales.",
            0.26,
            None,
            (MSFT, ANET),
            "FY2025",
        ),
        ("Microsoft accounted for 26% of our revenue.", 0.26, None, (MSFT, ANET), "FY2025"),
        (
            "Microsoft Corporation accounted for 26% of our revenues in 2025.",
            0.26,
            "2025",
            (MSFT, ANET),
            "FY2025",
        ),
        (
            "Microsoft accounted for approximately 10% of revenue in fiscal 2025.",
            0.10,
            None,
            (MSFT, ANET),
            "FY2025",
        ),
        (RESPECTIVE_NAMES, 0.26, None, (MSFT, ANET), "FY2025"),
        (RESPECTIVE_NAMES, 0.15, "fiscal 2025", (META, ANET), "FY2025"),
        (
            "Microsoft, Meta Platforms, and Intel accounted for 26%, 15%, and 11% of "
            "revenue in fiscal 2025, respectively.",
            0.26,
            None,
            (MSFT, ANET),
            "FY2025",
        ),
        (RESPECTIVE_YEARS, 0.20, "FY2024", (MSFT, ANET), "FY2024"),
        (RESPECTIVE_YEARS, 0.18, None, (MSFT, ANET), "FY2023"),
        (FIXTURE_LIKE, 0.20, "FY2024", (MSFT, ANET), "FY2024"),
        (FIXTURE_LIKE, 0.16, None, (MSFT, ANET), "FY2022"),
    ],
)
def test_template_forms_pass_with_their_period(
    sentence: str, value: float, period: str | None, entities: tuple[Entity, ...], tied: str
) -> None:
    found = check(sentence, value, period, entities=entities)
    assert (found.result, found.reason, found.period) == (VerifierResult.EXACT, None, tied)
    assert found.value_span is not None
    start, end = found.value_span
    assert (PAD + sentence)[start:end] == f"{round(value * 100)}%"


ONE_COMPANY = [
    "Customers other than Microsoft accounted for 26% of our revenue in fiscal 2025.",
    "Excluding Microsoft, our top ten customers accounted for 26% of revenue in fiscal 2025.",
    "Revenue excluding Microsoft represented 26% of total revenue in fiscal 2025.",
    "Sales to customers in China, including Microsoft, accounted for 26% of our revenue "
    "in fiscal 2025.",
    "Microsoft's partner OpenAI accounted for 26% of our revenue in fiscal 2025.",
    "OpenAI, a Microsoft partner, accounted for 26% of our revenue in fiscal 2025.",
    "Acme, which competes with Microsoft, accounted for 26% of our revenue in fiscal 2025.",
    "Acme, which was acquired by Microsoft in 2026, accounted for 26% of our revenue in "
    "fiscal 2025.",
    "Unlike Microsoft, Customer A accounted for 26% of our revenue in fiscal 2025.",
    "Our largest customer, a hyperscaler similar to Microsoft, accounted for 26% of "
    "revenue in fiscal 2025.",
    "An indirect customer which primarily purchases our products through system "
    "integrators, including Microsoft, is estimated to have represented 26% of total "
    "revenue in fiscal 2025.",
    "An indirect customer, which buys our products through system integrators including "
    "Microsoft, is estimated to have represented 26% of total revenue in fiscal 2025.",
    "Revenue through resellers that serve Microsoft was 26% of total revenue in fiscal 2025.",
    "Microsoft accounted for 26% of our deferred revenue as of December 31, 2025.",
    "Microsoft represented 26% of unbilled revenue at year end 2025.",
    "Microsoft accounted for 26% of our switching revenue in fiscal 2025.",
    "Microsoft accounted for 26% of sales of our 800G switches in fiscal 2025.",
    "Microsoft accounted for 26% of AI revenue in fiscal 2025.",
    "Microsoft accounted for 26% of non-GAAP revenue in fiscal 2025.",
    "Microsoft accounted for 26% of our gross profit and revenue in fiscal 2025.",
    "Microsoft holds a 26% share of cloud revenue in 2025.",
    "Microsoft has stated that Azure accounts for 26% of its revenue in fiscal 2025.",
    "Microsoft did not account for 26% of our revenue in fiscal 2025.",
    "Microsoft was not a customer that represented 26% of revenue in fiscal 2025.",
    "We expect Microsoft to account for approximately 26% of revenue in fiscal 2025.",
    "If Microsoft were to reduce purchases, a loss of 26% of revenue in fiscal 2025 could result.",
    "The loss of Microsoft would reduce our revenue by 26% in fiscal 2025.",
    "Microsoft contributed 26% of the revenue gain in fiscal 2025.",
    "Revenue from Microsoft is subject to a 26% withholding tax in fiscal 2025.",
    "Sales to Microsoft carry a 26% discount in fiscal 2025.",
    "Under the agreement we pay Microsoft a revenue share of 26% in fiscal 2025.",
    "Microsoft represented 26% of remaining performance obligations, or revenue to be "
    "recognized, in fiscal 2025.",
    "Microsoft accounted for 26% of revenue in fiscal 2025 on a constant-currency basis.",
    "Microsoft accounted for 26% of our revenue from hyperscalers in fiscal 2025.",
    "On a pro forma basis, Microsoft accounted for 26% of total revenue in fiscal 2025.",
    "Microsoft is estimated to have represented 26% of total revenue in fiscal 2025.",
    "Microsoft accounted for 26%(1) of revenue in fiscal 2025.",
    "Microsoft accounted for 26% of Arista's revenue in fiscal 2025.",
    "Microsoft accounted for 26% of our revenue in fiscal 2025 and 2024.",
    "Microsoft accounted for 26% of revenue in fiscal 2025 and 16% in fiscal 2024.",
    "Microsoft accounted for 26% of revenue in fiscal 2025 compared with 16% in fiscal 2024.",
    "Sales were 26% to Microsoft and 15% to Meta Platforms in fiscal 2025.",
    "Microsoft has accounted for 26% of our revenue in fiscal 2025.",
]
LISTS = [
    "Microsoft and Meta Platforms accounted for 26% and 15% of revenue, respectively, "
    "and Intel and Nvidia for 10% and 8% of revenue, respectively, in fiscal 2025.",
    "Procter and Gamble, Microsoft and Meta Platforms accounted for 30%, 26% and 15% of "
    "revenue in fiscal 2025, respectively.",
    "Acme and Microsoft accounted for 15% and 26% of revenue in fiscal 2025, respectively.",
    "Microsoft and Meta Platforms accounted for 26%(1) and 15%(2) of revenue in fiscal "
    "2025, respectively.",
    "Microsoft accounted for 26% and 15% of our hardware and software revenue in fiscal "
    "2025 and 2024, respectively.",
    "Microsoft and Meta Platforms accounted for 26% and 15% of our cloud and enterprise "
    "revenue in fiscal 2025, respectively.",
    "Sales to Microsoft, which acquired Acme, were 26% and 20% of revenue in fiscal 2025 "
    "and 2024, respectively.",
    "Sales to Acme and Beta, which resell to Microsoft and Meta Platforms, were 26% and "
    "15% of revenue in fiscal 2025, respectively.",
    "Microsoft and Meta Platforms's suppliers Acme and Beta accounted for 26% and 15% of "
    "our revenue in fiscal 2025, respectively.",
    "Acme accounted for 26% and 20% of revenue in fiscal 2025 and 2024, respectively, "
    "and buys from Microsoft.",
    "Our distributors, who resell to Microsoft and Meta Platforms, accounted for 26% and "
    "15% of revenue in fiscal 2025, respectively.",
    "Microsoft and its affiliates combined accounted for 26% of total revenue in fiscal 2025.",
    "Microsoft and Meta Platforms accounted for 26%, 15% and 9% of revenue in fiscal "
    "2025, respectively.",
]


@pytest.mark.parametrize("sentence", [*ONE_COMPANY, *LISTS])
def test_any_clause_outside_the_template_fails(sentence: str) -> None:
    found = check(sentence, 0.26)
    assert found.result == VerifierResult.FAILED
    assert found.reason is not None


@pytest.mark.parametrize(
    ("sentence", "value", "period", "entities", "reason"),
    [
        (RESPECTIVE_NAMES, 0.15, None, (MSFT, ANET), WRONG_PAIRING),
        (
            "Revenue from Microsoft and Meta Platforms was 26% and 15% of total revenue, "
            "respectively.",
            0.15,
            None,
            (MSFT, ANET),
            WRONG_PAIRING,
        ),
        (
            "Sales to Customer A, Customer B and Microsoft were 22%, 14% and 11% of revenue "
            "in fiscal 2025, respectively.",
            0.11,
            None,
            (MSFT, ANET),
            NOT_TEMPLATE,
        ),
        (
            "Microsoft accounted for 20% of revenue in FY24 and 16% in FY23.",
            0.16,
            "FY2024",
            (MSFT, ANET),
            NOT_TEMPLATE,
        ),
        (
            "Fiscal 2024 and 2023 revenue from Microsoft was 20% and 16% of total revenue, "
            "respectively.",
            0.16,
            "FY2024",
            (MSFT, ANET),
            NOT_TEMPLATE,
        ),
        (
            "Sales to Microsoft accounted for 19% of total revenue in fiscal 2025.",
            0.19,
            "Q3 FY2025",
            (MSFT, ANET),
            PERIOD_FORM,
        ),
        (
            "Sales to Microsoft accounted for 19% of total revenue in fiscal 2025.",
            0.19,
            "FY2024 and FY2025",
            (MSFT, ANET),
            PERIOD_FORM,
        ),
        (
            "Sales to Microsoft accounted for 19% of total revenue in fiscal 2025.",
            0.19,
            "FY2024",
            (MSFT, ANET),
            PERIOD_MISMATCH,
        ),
        (
            "Sales to Microsoft represented 20%, 20% and 18% of our total revenue for "
            "fiscal 2025, 2024 and 2023, respectively.",
            0.20,
            None,
            (MSFT, ANET),
            AMBIGUOUS,
        ),
        (
            "In fiscal 2025, Microsoft accounted for 19% of total revenue in fiscal 2025.",
            0.19,
            None,
            (MSFT, ANET),
            NOT_TEMPLATE,
        ),
    ],
)
def test_pairing_and_period_failures_name_their_reason(
    sentence: str, value: float, period: str | None, entities: tuple[Entity, ...], reason: str
) -> None:
    found = check(sentence, value, period, entities=entities)
    assert (found.result, found.reason) == (VerifierResult.FAILED, reason)


def test_another_company_as_subject_fails() -> None:
    first = "Sales to Meta Platforms accounted for 19% of total revenue in fiscal 2025."
    found = check(f"{first} Microsoft is also a customer.", 0.19, quote=first)
    assert (found.result, found.reason) == (VerifierResult.FAILED, OTHER_COMPANY)
