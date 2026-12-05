import hashlib
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.dists import Beta, BetaParams
from ripple_contracts.enums import (
    ClaimUnit,
    DistKind,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import Claim, Document, Evidence, Slot
from ripple_research.schemas import ExtractedClaim
from ripple_research.slotref import edge_ref
from ripple_research.slots.merge import best_exposure, evidence_pool, latest_period, merge_exposure
from ripple_research.slots.pools import stored_evidence
from ripple_research.slots.writeback import EdgeFill, updated_edge
from ripple_research.verify.claims import ClaimInput, check_claim
from ripple_testing.research import annual_meta, research_kb

NOW = datetime(2026, 12, 4, tzinfo=UTC)
SLOT_ID = "edge:msft>anet:supplier:exposure"
QUOTE = (
    "Sales to Microsoft represented 26%, 20% and 18% of our total revenue for fiscal 2025, "
    "2024 and 2023, respectively."
)
TEXT = f"Arista Networks annual report. {QUOTE} We depend on Microsoft."


def exposure_slot() -> Slot:
    return Slot(
        slot_id=SLOT_ID,
        kind=SlotKind.EDGE_EXPOSURE,
        subject_id="anet",
        label="l",
        dist=Beta(kind=DistKind.BETA, params=BetaParams(mean=0.05, n_eff=4)),
        confidence=0.2,
        n_eff=4,
        status=SlotStatus.OPEN,
    )


def filing(text: str) -> Document:
    sha = hashlib.sha256(text.encode()).hexdigest()
    return Document(
        doc_id="doc_" + sha[:16],
        url="https://www.sec.gov/Archives/edgar/data/1596532/x/anet-10k.htm",
        title="Arista Networks 10-K",
        publisher="SEC",
        tier=SourceTier.FILING,
        published_at=date(2026, 2, 17),
        fetched_at=NOW,
        sha256=sha,
        storage_path="x",
    )


def test_one_quote_with_three_years_gives_three_claims_and_the_latest_wins() -> None:
    kb = research_kb()
    document = kb.add_document(filing(TEXT), TEXT)
    slot = exposure_slot()
    stored: list[Evidence] = []
    for value, period in ((0.18, "FY2023"), (0.26, "FY2025"), (0.20, "FY2024")):
        claim = ExtractedClaim(
            slot_id=SLOT_ID,
            quote=QUOTE,
            value=value,
            unit="fraction",
            period=period,
            subject="Microsoft",
            object="Arista Networks",
        )
        meta = annual_meta("0001596532")
        item = ClaimInput(claim, slot, document, TEXT, "msft", kb.list_entities(), "m", meta)
        checked = check_claim(item, NOW)
        assert checked.accepted, checked.reason
        stored.append(stored_evidence(kb, checked.evidence))
    assert len({e.evidence_id for e in stored}) == 3
    assert [(e.claim.value, e.claim.period) for e in stored] == [
        (0.18, "FY2023"),
        (0.26, "FY2025"),
        (0.20, "FY2024"),
    ]
    pool = evidence_pool([], stored)
    best = best_exposure(pool)
    assert best is not None
    assert (best.claim.value, best.claim.period) == (0.26, "FY2025")
    merged = merge_exposure(slot, pool, stored)
    assert merged is not None
    assert isinstance(merged.dist, Beta)
    assert merged.dist.params.mean == pytest.approx(0.26)
    ref = edge_ref(SLOT_ID)
    assert ref is not None
    edge = next(e for e in kb.edges_between(["msft", "anet"]) if e.edge_id == str(ref.edge))
    written = updated_edge(edge, EdgeFill(ref.edge, merged, None, pool), NOW)
    assert (written.exposure_mean, written.period) == (0.26, "FY2025")


def item(claim_id: str, value: float, period: str | None, sha: str = "a" * 64) -> Evidence:
    document = filing("x").model_copy(update={"doc_id": "doc_" + sha[:16], "sha256": sha})
    claim = Claim(
        claim_id=claim_id,
        doc_id=document.doc_id,
        span_start=0,
        span_end=30,
        quote="q" * 30,
        slot_kind=SlotKind.EDGE_EXPOSURE,
        subject_id="msft",
        object_id="anet",
        value=value,
        unit=ClaimUnit.FRACTION,
        period=period,
        extractor_model="m",
        verifier_result=VerifierResult.EXACT,
        created_at=NOW,
    )
    return scored_evidence(claim, document)


@pytest.mark.parametrize(
    "ids", [("clm_0000000000000001", "clm_ffffffffffffffff"), ("clm_ffffffffffffffff", "clm_0")]
)
def test_the_latest_period_is_chosen_before_collapsing_by_origin(ids: tuple[str, str]) -> None:
    pool = [item(ids[0], 0.26, "FY2025"), item(ids[1], 0.18, "FY2023")]
    best = best_exposure(pool)
    assert best is not None
    assert (best.claim.value, best.claim.period) == (0.26, "FY2025")


def test_claims_without_a_period_take_no_part_in_values() -> None:
    old = item("clm_1111111111111111", 0.16, None, "b" * 64)
    pool = [item("clm_2222222222222222", 0.26, "FY2025"), old]
    best = best_exposure(pool)
    assert best is not None
    assert best.claim.value == 0.26
    assert latest_period([old]) == []


def test_same_origin_and_period_picks_by_content_not_by_id() -> None:
    low = item("clm_ffffffffffffffff", 0.20, "FY2025")
    high = item("clm_0000000000000000", 0.21, "FY2025")
    for pool in ([low, high], [high, low]):
        chosen = latest_period(pool)
        assert [e.claim.value for e in chosen] == [0.21]
