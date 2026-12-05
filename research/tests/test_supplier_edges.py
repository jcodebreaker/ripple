from datetime import UTC, date, datetime

import pytest

from ripple_contracts.dists import Beta, BetaParams
from ripple_contracts.enums import (
    ClaimUnit,
    DistKind,
    ExposureBasis,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import Claim, Document, FilingMeta, Slot
from ripple_research.schemas import ExtractedClaim
from ripple_research.slotref import edge_ref
from ripple_research.slots.writeback import EdgeFill, updated_edge
from ripple_research.verify.claims import BAD_EXPOSURE, Checked, ClaimInput, check_claim
from ripple_research.verify.quotes import NOT_SUPPLIER, ClaimCheck, verify_claim
from ripple_testing import InMemoryKB
from ripple_testing.research import research_kb

NOW = datetime(2026, 12, 4, tzinfo=UTC)
BASE = research_kb().list_entities()
QCOM = next(e for e in BASE if e.entity_id == "qcom").model_copy(update={"cik": "0000804328"})
UNIVERSE = [e for e in BASE if e.entity_id != "qcom"] + [QCOM]
TEXT = (
    "QUALCOMM Incorporated annual report. Samsung accounted for 13% of our revenues in "
    "fiscal 2024. Apple accounted for 24% of our revenues in fiscal 2024."
)
QUOTE = "Samsung accounted for 13% of our revenues in fiscal 2024."
URL = "https://www.sec.gov/Archives/edgar/data/804328/000080432824000077/qcom-20240929.htm"
META = FilingMeta(
    url=URL,
    form_type="10-K",
    document_type="10-K",
    registrant_cik="0000804328",
    registrant_name="QUALCOMM INC/DE",
    filed=date(2024, 11, 6),
    period_of_report=date(2024, 9, 29),
)
DOCUMENT = Document(
    doc_id="doc_x",
    url=URL,
    title="QCOM 10-K",
    publisher="SEC",
    form_type="10-K",
    tier=SourceTier.FILING,
    published_at=date(2024, 11, 6),
    fetched_at=datetime(2024, 11, 7, tzinfo=UTC),
    sha256="0" * 64,
    storage_path="x",
)


def checked(kind: str, share: str = "13%", nudge: float = 0.0) -> Checked:
    slot_id = f"edge:samsung>qcom:{kind}:exposure"
    slot = Slot(
        slot_id=slot_id,
        kind=SlotKind.EDGE_EXPOSURE,
        subject_id="qcom",
        label="l",
        confidence=0.3,
        n_eff=2,
        status=SlotStatus.KB,
    )
    claim = ExtractedClaim(
        slot_id=slot_id,
        quote=QUOTE.replace("13%", share),
        value=float(share[:-1]) / 100 + nudge,
        unit="fraction",
        period="FY2024",
        subject="Samsung",
        object="Qualcomm",
    )
    text = TEXT.replace("13%", share)
    item = ClaimInput(claim, slot, DOCUMENT, text, "nvda", UNIVERSE, "replay:haiku", META)
    return check_claim(item, NOW)


def outcome(found: Checked) -> tuple[bool, str | None]:
    return found.accepted, found.reason


@pytest.mark.parametrize("kind", ["customer", "rival"])
def test_values_on_customer_and_rival_edges_are_refused(kind: str) -> None:
    assert outcome(checked(kind)) == (False, NOT_SUPPLIER)


def test_the_same_value_on_a_supplier_edge_passes() -> None:
    assert outcome(checked("supplier")) == (True, None)
    assert outcome(checked("supplier", "130%")) == (False, BAD_EXPOSURE)


def test_stored_value_is_parsed_from_the_quote() -> None:
    found = checked("supplier", nudge=0.0004)
    assert found.accepted
    assert found.evidence.claim.value == 0.13
    assert found.evidence.claim.extractor_model == "replay:haiku"


def test_a_check_without_an_edge_type_is_refused() -> None:
    pair = tuple(e for e in UNIVERSE if e.entity_id in ("samsung", "qcom"))
    check = ClaimCheck(
        QUOTE, 0.13, ClaimUnit.FRACTION, None, frozenset({"samsung", "qcom"}), pair, meta=META
    )
    found = verify_claim(TEXT, check, {"qcom"})
    assert (found.result, found.reason) == (VerifierResult.FAILED, NOT_SUPPLIER)


def test_write_back_ignores_values_on_non_supplier_edges() -> None:
    known = InMemoryKB().edges_between(["msft", "anet"])
    edge = next(e for e in known if e.edge_id == "msft>anet:supplier").model_copy(
        update={"exposure_basis": ExposureBasis.CLASS_PRIOR, "exposure_mean": 0.1}
    )
    document = DOCUMENT.model_copy(update={"published_at": date(2026, 2, 17)})
    claim = Claim(
        claim_id="clm_" + "b" * 16,
        doc_id=document.doc_id,
        span_start=0,
        span_end=30,
        quote="q" * 30,
        slot_kind=SlotKind.EDGE_EXPOSURE,
        subject_id="msft",
        object_id="anet",
        value=0.26,
        unit=ClaimUnit.FRACTION,
        period="FY2025",
        extractor_model="m",
        verifier_result=VerifierResult.EXACT,
        created_at=NOW,
    )
    pool = [scored_evidence(claim, document)]
    slot = Slot(
        slot_id="edge:msft>anet:customer:exposure",
        kind=SlotKind.EDGE_EXPOSURE,
        subject_id="anet",
        label="l",
        dist=Beta(kind=DistKind.BETA, params=BetaParams(mean=0.26, n_eff=40)),
        confidence=0.6,
        n_eff=40,
        status=SlotStatus.OPEN,
    )
    for kind, moved in (("customer", False), ("rival", False), ("supplier", True)):
        ref = edge_ref(f"edge:msft>anet:{kind}:exposure")
        assert ref is not None
        written = updated_edge(edge, EdgeFill(ref.edge, slot, None, pool), NOW)
        assert (written.exposure_basis == ExposureBasis.DISCLOSED) is moved
        assert (written.exposure_mean == pytest.approx(0.26)) is moved
