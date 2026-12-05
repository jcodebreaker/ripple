import pytest

from ripple_contracts.enums import ClaimUnit, EdgeType, VerifierResult
from ripple_research.text.sentences import (
    HEADING_LINE_CHARS,
    covers,
    narrow_bounds,
    previous_sentence,
    sentence_bounds,
)
from ripple_research.verify.quotes import ClaimCheck, Verification, verify_claim
from ripple_research.verify.tie import DISQUALIFIED, SCOPED, SPLIT
from ripple_testing.research import annual_meta, research_kb

UNIVERSE = research_kb().list_entities()
BY_ID = {e.entity_id: e for e in UNIVERSE}
MSFT, ANET = BY_ID["msft"], BY_ID["anet"]
PAD = "Arista Networks designs switches for cloud networks. "
FULL = "Microsoft accounted for 26% of revenue in fiscal 2025."
BARE = "Microsoft accounted for 26% of revenue in fiscal 2025"
CUT = "Microsoft accounted for 26% of our revenue"


def verdict(text: str, quote: str, period: str | None = "FY2025") -> Verification:
    check = ClaimCheck(
        quote=quote,
        value=0.26,
        unit=ClaimUnit.FRACTION,
        period=period,
        resolved_ids=frozenset({"msft", "anet"}),
        slot_entities=(MSFT, ANET),
        universe=UNIVERSE,
        meta=annual_meta(ANET.cik),
        edge_type=EdgeType.SUPPLIER,
    )
    return verify_claim(PAD + text, check, {"anet"})


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        (
            "Sales to Microsoft accounted for 26% of our revenue\nin fiscal 2023, "
            "compared with 12% in fiscal 2025.",
            "Sales to Microsoft accounted for 26% of our revenue",
        ),
        (CUT + "\nin the Americas region in fiscal 2025.", CUT),
        (
            "Sales to Microsoft were 26% of net revenue\nfrom our switching products in "
            "fiscal 2025.",
            "Sales to Microsoft were 26% of net revenue",
        ),
        (CUT + "\nexcluding services in fiscal 2025.", CUT),
        (
            "Sales to Acme Holdings, a reseller to\nMicrosoft accounted for 26% of our revenue in "
            "fiscal 2025.",
            "Microsoft accounted for 26% of our revenue in fiscal 2025",
        ),
        (
            "Customers that buy through our partner\nMicrosoft accounted for 26% of our revenue in "
            "fiscal 2025.",
            "Microsoft accounted for 26% of our revenue in fiscal 2025",
        ),
        (
            "Revenue recognized by our joint venture with\nMicrosoft accounted for 26% of our "
            "revenue in fiscal 2025.",
            "Microsoft accounted for 26% of our revenue in fiscal 2025",
        ),
        ("Discontinued operations\n" + FULL, FULL),
        ("Acme Optical, acquired in fiscal 2025\n" + FULL, FULL),
        ("The following describes Acme Optical, which we acquired in fiscal 2025. " + FULL, FULL),
        (BARE + "\n(attributable to our Acme subsidiary).", FULL[:-1]),
        (BARE + "; these sales are recorded by our Acme subsidiary.", BARE),
        ("For our Acme subsidiary only; " + FULL, FULL),
        ("Acme subsidiary | " + BARE + " |", BARE),
        ("Acme subsidiary\t" + FULL, FULL),
        ("Customers of our former Acme division:\n- " + FULL, FULL),
        ("Assuming the merger closed... " + FULL, FULL),
        ("Acme's CEO said: \"" + FULL + '"', FULL),
        (BARE + "; excluding Acme, the share was lower.", BARE),
        (BARE + "\nfrom our discontinued Acme business.", BARE),
        (BARE + "\nfrom products of our Acme subsidiary.", BARE),
        ("Our backlog grew\u2026 " + FULL, FULL),
    ],
)
def test_wrapped_lines_and_neighbouring_clauses_fail_closed(text: str, quote: str) -> None:
    assert verdict(text, quote, None).result == VerifierResult.FAILED


@pytest.mark.parametrize(
    "text", ["Did you know? " + FULL, "Microsoft is a customer. " + FULL, FULL + "\nApple is not."]
)
def test_clean_sentence_boundaries_still_pass(text: str) -> None:
    assert verdict(text, FULL).period == "FY2025"


def test_a_wrapped_period_is_read_from_the_next_line() -> None:
    text = "Microsoft accounted for 26% of our total revenue\nfor the year ended December 31, 2023."
    quote = "Microsoft accounted for 26% of our total revenue"
    assert verdict(text, quote, "FY2025").result == VerifierResult.FAILED
    assert verdict(text, quote, None).period == "FY2023"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("We divested Acme in fiscal 2024.\n\n" + FULL, SCOPED),
        ("For our Acme subsidiary only; " + FULL, DISQUALIFIED),
        ("Assuming the deal closed... " + FULL, SPLIT),
        ("Acme | " + FULL, SPLIT),
    ],
)
def test_context_reasons(text: str, reason: str) -> None:
    assert verdict(text, FULL).reason == reason


def test_coverage_and_previous_sentence_helpers() -> None:
    text = "One. Two; three\nfour. Five"
    position = text.index("three")
    wide = sentence_bounds(text, position)
    assert text[slice(*wide)].strip() == "Two; three\nfour."
    narrow = narrow_bounds(text, position)
    assert text[slice(*narrow)] == " three\nfour"
    assert not covers(text, narrow, wide)
    whole = narrow_bounds(text, text.index("Two"))
    assert text[slice(*whole)] == " Two"
    assert covers(text, (wide[0], wide[1] - 1), wide)
    assert previous_sentence(text, wide[0]).strip() == "One."
    assert previous_sentence(text, 0) == ""
    assert previous_sentence("  . Two", 3) == ""


@pytest.mark.parametrize(
    "before",
    [
        "Acme was spun off in 2024.",
        "Acme was spinning off its optics unit.",
        "The table below relates to Acme, which is held for sale.",
        "We sold our Acme business in 2025.",
        "Acme was disposed of in 2025.",
        "Acme was deconsolidated in 2025.",
        "The following relates only to our Networking segment.",
        "The following relates to our Acme division.",
        "These figures are for Acme, an equity-method affiliate.",
        "These figures are for Acme, an equity method investment.",
        "The following relates to Acme, our wholly owned unit.",
        "The following relates to our Acme business unit.",
        "Before the carve-out of Acme, the figures were different.",
        "We acquired Acme in 2024. Acme sells to cloud companies.",
    ],
)
def test_scope_words_up_to_two_sentences_back_fail_closed(before: str) -> None:
    found = verdict(before + " " + FULL, FULL)
    assert (found.result, found.reason) == (VerifierResult.FAILED, SCOPED)


def test_scope_words_three_sentences_back_are_out_of_reach() -> None:
    text = "We acquired Acme in 2024. Acme sells to cloud companies. It grew. " + FULL
    assert verdict(text, FULL).period == "FY2025"


def test_a_short_capitalised_line_after_the_value_is_not_its_year() -> None:
    text = "Microsoft accounted for 26% of our net revenue\nIn 2023\n\nOther text."
    found = verdict(text, "Microsoft accounted for 26% of our net revenue", None)
    assert (found.result, found.reason) == (VerifierResult.FAILED, SPLIT)


@pytest.mark.parametrize(
    "heading",
    [
        "\nCustomer Concentration",
        "\n\nCONCENTRATION OF CREDIT RISK",
        "\nMajor Customers:",
        "\nConcentrations",
        "Our sales are global.\nCustomers",
    ],
)
def test_a_known_heading_on_its_own_line_is_its_own_sentence(heading: str) -> None:
    found = verdict(heading + "\n" + FULL, FULL)
    assert (found.result, found.period) == (VerifierResult.EXACT, "FY2025")


SHORT = "Microsoft accounted for 26% of our revenue."


@pytest.mark.parametrize(
    "text",
    [
        "Revenue in fiscal 2023 from our largest\ncustomers\n",
        "In fiscal 2023, sales to our two largest\ncustomers:\n",
        "For fiscal 2023 we disclose\ncustomer concentration\n",
        "In fiscal 2023 the following were\nconcentrations of credit risk\n",
        "Sales in fiscal 2023 are shown below. Customers\n",
        "Fiscal 2023\nMajor customers\n",
        "Amounts below do not include sales to\ncustomers\n",
        "Revenue from distributors other than\ncustomers\n",
        "Revenue in fiscal 2023 from our\nCustomers\n",
    ],
)
def test_a_heading_word_that_is_not_a_whole_line_after_a_break_stays_joined(text: str) -> None:
    assert verdict(text + SHORT, SHORT, None).result == VerifierResult.FAILED


@pytest.mark.parametrize(
    "heading",
    ["Fiscal 2023", "Sales to Meta", "Meta", "Discontinued Operations", "Customers of Acme"],
)
def test_other_heading_lines_stay_joined_and_fail(heading: str) -> None:
    assert verdict(heading + "\n" + FULL, FULL, None).result == VerifierResult.FAILED


@pytest.mark.parametrize(("width", "split"), [(HEADING_LINE_CHARS, True), (41, False)])
def test_a_short_capitalised_line_is_at_most_forty_characters(width: int, split: bool) -> None:
    text = "Microsoft accounted for 26% of our revenue\n" + "I" * width + "\n\nOther."
    end = narrow_bounds(text, text.index("26"))[1]
    assert (text[end] == "\n" and end < text.index("I")) is split


def test_a_heading_at_the_very_start_of_the_text_counts() -> None:
    text = "Customers\n" + FULL
    assert text[slice(*sentence_bounds(text, text.index("26")))] == FULL
