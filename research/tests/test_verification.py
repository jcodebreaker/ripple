import json
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import (
    ClaimUnit,
    EdgeType,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.evidence import find_span
from ripple_contracts.models import Document, Entity, Slot
from ripple_research.backends.fixtures import load_manifest
from ripple_research.schemas import ExtractedClaim
from ripple_research.text.grammar import WRONG_PAIRING
from ripple_research.text.names import (
    context_window,
    document_filers,
    first_mention,
    is_mentioned,
    resolve_name,
)
from ripple_research.verify.claims import ClaimInput, check_claim
from ripple_research.verify.quotes import (
    BAD_LENGTH,
    NOT_FOUND,
    WRONG_COMPANIES,
    ClaimCheck,
    verify_claim,
)
from ripple_research.verify.tie import FRACTION_CHARACTER, NOT_STATED, PERIOD_MISMATCH
from ripple_testing.research import FIXTURES, annual_meta, research_kb

UNIVERSE = research_kb().list_entities()
ENTITIES = {e.entity_id: e for e in UNIVERSE}
NVDA, MSFT, ANET, META = (ENTITIES[i] for i in ("nvda", "msft", "anet", "meta"))
PAD = "Arista Networks sells switches. " * 3
NOW = datetime(2026, 12, 4, tzinfo=UTC)


def verify(
    text: str,
    quote: str,
    value: float | None,
    period: str | None = None,
    ids: frozenset[str] = frozenset({"msft", "anet"}),
    entities: tuple[Entity, ...] = (MSFT, ANET),
    fiscal: int | None = 2025,
) -> tuple[VerifierResult, str | None, float | None]:
    end = date(fiscal, 12, 31) if fiscal else None
    meta = annual_meta(ANET.cik, end)
    check = ClaimCheck(
        quote,
        value,
        ClaimUnit.FRACTION,
        period,
        ids,
        entities,
        UNIVERSE,
        meta=meta,
        edge_type=EdgeType.SUPPLIER,
    )
    found = verify_claim(PAD + text, check, {"anet"})
    return found.result, found.reason, found.value


YEARS = (
    "Sales to our largest customer Microsoft represented 20%, 18% and 16% of our total revenue "
    "for fiscal 2024, 2023 and 2022, respectively."
)
PAIRS = "Microsoft and Meta Platforms accounted for 20% and 15% of our total revenue, respectively."


@pytest.mark.parametrize(
    ("text", "value", "period", "result", "reason"),
    [
        (YEARS, 0.16, "FY2024", VerifierResult.FAILED, PERIOD_MISMATCH),
        (YEARS, 0.20, "FY2024", VerifierResult.EXACT, None),
        (YEARS, 0.16, "fiscal 2022", VerifierResult.EXACT, None),
        (YEARS, 0.18, "FY2021", VerifierResult.FAILED, PERIOD_MISMATCH),
        (YEARS, 0.18, None, VerifierResult.EXACT, None),
        (PAIRS, 0.15, None, VerifierResult.FAILED, WRONG_PAIRING),
        (PAIRS, 0.20, None, VerifierResult.EXACT, None),
        (
            "Microsoft accounted for 21% of revenue in fiscal 2025.",
            0.21,
            "FY2025",
            VerifierResult.EXACT,
            None,
        ),
        (
            "Microsoft accounted for 21% of revenue in fiscal 2025.",
            0.22,
            None,
            VerifierResult.FAILED,
            NOT_STATED,
        ),
    ],
)
def test_values_tie_to_their_period_and_company(
    text: str, value: float, period: str | None, result: VerifierResult, reason: str | None
) -> None:
    found = verify(text, text, value, period)
    assert found[:2] == (result, reason)


def test_meta_gets_its_own_share_from_a_respectively_list() -> None:
    found = verify(
        PAIRS, PAIRS, 0.15, ids=frozenset({"meta", "anet"}), entities=(META, ANET), fiscal=2025
    )
    assert found[:2] == (VerifierResult.EXACT, None)
    assert found[2] == pytest.approx(0.15)


@pytest.mark.parametrize(
    ("text", "value", "reason"),
    [
        (
            "Microsoft accounted for \u00bd% of our total revenue in fiscal 2025.",
            0.02,
            FRACTION_CHARACTER,
        ),
        (
            "Microsoft accounted for \u00bd% of our total revenue in fiscal 2025.",
            0.005,
            FRACTION_CHARACTER,
        ),
        ("Microsoft revenue declined -12% while it was a customer of ours.", 0.12, NOT_STATED),
        ("Microsoft accounted for 12,34% of our total revenue.", 0.1234, NOT_STATED),
        ("Microsoft accounted for 1,5% of our total revenue.", 0.015, NOT_STATED),
    ],
)
def test_malformed_and_signed_numbers_fail(text: str, value: float, reason: str) -> None:
    assert verify(text, text, value)[:2] == (VerifierResult.FAILED, reason)


def test_quote_location_failures() -> None:
    assert verify(YEARS, "too short", None)[:2] == (VerifierResult.FAILED, BAD_LENGTH)
    absent = "Microsoft is not a customer of ours at all."
    assert verify(YEARS, absent, None)[:2] == (VerifierResult.FAILED, NOT_FOUND)
    one_side = verify(YEARS, YEARS, 0.2, "FY2024", frozenset({"msft"}))
    assert one_side[:2] == (VerifierResult.FAILED, WRONG_COMPANIES)
    assert verify(YEARS, YEARS, None)[:2] == (VerifierResult.PARTIAL, None)


def test_anonymous_customer_near_a_hyphenated_name_fails() -> None:
    text = (
        "We sell to many companies. Customer A accounted for 22% of revenue. "
        + "x" * 300
        + " We maintain a coherent supply strategy with Microsoft-adjacent partners."
    )
    result, reason, _ = verify(text, "Customer A accounted for 22% of revenue.", 0.22)
    assert result == VerifierResult.FAILED
    assert reason == "Microsoft is not named in the quote's sentence or paragraph"


def test_counterparty_must_share_the_sentence_or_paragraph() -> None:
    text = (
        "Microsoft is a customer.\n"
        + "Filler sentence. " * 5
        + "\nOne customer was 20% of revenue."
    )
    result, reason, _ = verify(text, "One customer was 20% of revenue.", 0.2)
    assert (result, reason) == (
        VerifierResult.FAILED,
        "Microsoft is not named in the quote's sentence or paragraph",
    )
    lines = "one\nsecond line. target here. after\nthird"
    span = (lines.index("target"), lines.index(" after") - 1)
    assert context_window(lines, span, 600) == (lines.index("second"), lines.index("\nthird"))
    assert context_window(lines, span, 3) == (span[0] - 3, span[1] + 3)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Meta data is stored in tables.", False),
        ("We store meta data in tables.", False),
        ("Our largest customer is Meta.", True),
        ("Meta Platforms is our largest customer.", True),
        ("META shares fell.", True),
        ("Our customer is Facebook.", True),
    ],
)
def test_common_word_names_need_capitals_or_a_second_alias(text: str, named: bool) -> None:
    assert is_mentioned(text, META) is named


def test_entity_resolution() -> None:
    assert [e.entity_id for e in resolve_name("Arista Networks", UNIVERSE)] == ["anet"]
    bare = MSFT.model_copy(update={"aliases": []})
    assert not is_mentioned("We sell to Microsoft Azure.", bare)
    assert is_mentioned("We sell to Microsoft Azure.", MSFT)
    assert not is_mentioned("We sell to Microsoftish.", MSFT)
    first = first_mention("What if Microsoft cut spending on NVIDIA?", UNIVERSE)
    assert first is not None
    assert first.entity_id == "msft"


def _document(url: str, title: str, sha: str = "0" * 64) -> Document:
    return Document(
        doc_id="doc_" + sha[:16],
        url=url,
        title=title,
        publisher="SEC EDGAR",
        tier=SourceTier.FILING,
        published_at=date(2026, 1, 1),
        fetched_at=NOW,
        sha256=sha,
        storage_path="x",
    )


def test_document_filers_by_title_and_cik() -> None:
    titled = _document(
        "https://www.sec.gov/Archives/edgar/data/1/x.htm", "Arista Networks, Inc. 10-K"
    )
    assert document_filers(titled, [ANET, MSFT]) == {"anet"}
    with_cik = NVDA.model_copy(update={"cik": "0001045810"})
    by_cik = _document("https://www.sec.gov/Archives/edgar/data/1045810/x.htm", "Annual report")
    assert document_filers(by_cik, [with_cik]) == {"nvda"}


def _slot(slot_id: str, kind: SlotKind, subject: str) -> Slot:
    return Slot(
        slot_id=slot_id,
        kind=kind,
        subject_id=subject,
        label="l",
        confidence=0.5,
        n_eff=2,
        status=SlotStatus.OPEN,
    )


def test_two_suppliers_in_one_sentence_give_two_claims() -> None:
    sha = "54bb0b8588d1e77f03237180f7b1edba7ef297cdca4b549e8c45263da9357080"
    path = FIXTURES / "nvda_ceo_departure" / "docs" / f"{sha}.txt"
    text = path.read_text("utf-8")
    url = "https://www.sec.gov/Archives/edgar/data/1045810/x/nvda-20260125.htm"
    document = _document(url, "NVIDIA Corporation 10-K", sha)
    quote = "We purchase memory from SK Hynix Inc., Micron Technology, Inc., and Samsung."
    found = []
    for dst, name in (("skhynix", "SK Hynix Inc."), ("mu", "Micron Technology, Inc.")):
        slot = _slot(f"edge:nvda>{dst}:supplier:exists", SlotKind.EDGE_EXISTS, dst)
        claim = ExtractedClaim(
            slot_id=slot.slot_id,
            quote=quote,
            value=None,
            unit="text",
            period=None,
            subject="NVIDIA",
            object=name,
        )
        item = ClaimInput(claim, slot, document, text, "nvda", UNIVERSE, "hand-authored")
        found.append(check_claim(item, NOW))
    assert all(f.accepted for f in found)
    assert found[0].evidence.evidence_id != found[1].evidence.evidence_id
    assert [f.evidence.claim.object_id for f in found] == ["skhynix", "mu"]


@pytest.mark.parametrize("scenario", ["nvda_ceo_departure", "msft_capex_cut"])
def test_every_fixture_quote_is_in_its_document(scenario: str) -> None:
    manifest = load_manifest(FIXTURES / scenario)
    docs = {d.sha256[:16]: d for d in manifest.documents}
    for call in manifest.calls:
        if call.role != "extractor":
            continue
        meta = docs[call.key.split(":")[2]]
        text = (FIXTURES / scenario / "docs" / f"{meta.sha256}.txt").read_text("utf-8")
        for claim in json.loads(json.dumps(call.output))["claims"]:
            assert find_span(text, claim["quote"]) is not None, claim["quote"]


def test_stored_quotes_are_bounded() -> None:
    slot = _slot("edge:msft>anet:supplier:exists", SlotKind.EDGE_EXISTS, "anet")
    claim = ExtractedClaim(
        slot_id=slot.slot_id,
        quote="Microsoft " * 300,
        value=None,
        unit="text",
        period=None,
        subject="Microsoft",
        object="Arista",
    )
    document = _document("https://www.sec.gov/Archives/a.htm", "Arista Networks 10-K")
    checked = check_claim(ClaimInput(claim, slot, document, PAD, "msft", UNIVERSE, "m"), NOW)
    assert not checked.accepted
    assert checked.reason == BAD_LENGTH
    assert len(checked.evidence.claim.quote) == 800
