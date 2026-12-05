from dataclasses import dataclass
from datetime import datetime

from ripple_contracts.enums import ClaimUnit, SlotKind, VerifierResult
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.hashing import claim_id
from ripple_contracts.models import Claim, Document, Entity, Evidence, FilingMeta, Slot
from ripple_contracts.refs import EdgeSlot
from ripple_research.schemas import ExtractedClaim
from ripple_research.slotref import edge_ref, slot_entity_ids
from ripple_research.text.names import document_filers, resolve_name
from ripple_research.verify.filing import registrants
from ripple_research.verify.quotes import ClaimCheck, Verification, verify_claim

NOT_FOUND_SPAN = (-1, -1)
BAD_EXPOSURE = "an exposure must be a fraction between 0 and 1"
MAX_STORED_QUOTE = 800


@dataclass(frozen=True)
class Checked:
    slot_id: str
    evidence: Evidence
    accepted: bool
    reason: str | None


def target_slot(claim: ExtractedClaim, slots: dict[str, Slot]) -> Slot | None:
    slot = slots.get(claim.slot_id)
    if slot is None or slot.kind != SlotKind.EDGE_EXPOSURE or claim.value is not None:
        return slot
    ref = edge_ref(slot.slot_id)
    return slot if ref is None else slots.get(str(EdgeSlot(ref.edge, "exists")), slot)


def _resolved(claim: ExtractedClaim, universe: list[Entity]) -> frozenset[str]:
    names = [n for n in (claim.subject, claim.object) if n]
    return frozenset(e.entity_id for n in names for e in resolve_name(n, universe))


def _exposure_problem(slot: Slot, claim: ExtractedClaim, value: float | None) -> bool:
    if slot.kind != SlotKind.EDGE_EXPOSURE:
        return False
    return claim.unit != "fraction" or value is None or not 0.0 <= value <= 1.0


@dataclass(frozen=True)
class ClaimInput:
    claim: ExtractedClaim
    slot: Slot
    document: Document
    text: str
    hub_id: str
    universe: list[Entity]
    extractor_model: str
    meta: FilingMeta | None = None


def claim_filers(item: ClaimInput, entities: tuple[Entity, ...]) -> set[str]:
    if item.meta is not None:
        return registrants(item.meta, item.universe)
    return document_filers(item.document, entities)


def _verify(item: ClaimInput, entities: tuple[Entity, ...]) -> Verification:
    check = ClaimCheck(
        quote=item.claim.quote,
        value=item.claim.value,
        unit=ClaimUnit(item.claim.unit),
        period=item.claim.period,
        resolved_ids=_resolved(item.claim, item.universe),
        slot_entities=entities,
        universe=item.universe,
        tier=item.document.tier,
        meta=item.meta,
        edge_type=ref.edge.type if (ref := edge_ref(item.slot.slot_id)) else None,
    )
    verification = verify_claim(item.text, check, claim_filers(item, entities))
    failed = verification.result == VerifierResult.FAILED
    if not failed and _exposure_problem(item.slot, item.claim, verification.value):
        return Verification(VerifierResult.FAILED, verification.span, BAD_EXPOSURE)
    return verification


def check_claim(item: ClaimInput, now: datetime) -> Checked:
    ids = slot_entity_ids(item.slot, item.hub_id)
    by_id = {e.entity_id: e for e in item.universe}
    entities = tuple(by_id[i] for i in ids if i in by_id)
    verification = _verify(item, entities)
    span = verification.span or NOT_FOUND_SPAN
    quote = item.claim.quote[:MAX_STORED_QUOTE]
    accepted = verification.result != VerifierResult.FAILED
    claim = Claim(
        claim_id=claim_id(
            item.document.doc_id, span, item.slot.slot_id, quote, verification.value_span
        ),
        doc_id=item.document.doc_id,
        span_start=span[0],
        span_end=span[1],
        quote=quote,
        slot_kind=item.slot.kind,
        subject_id=ids[0],
        object_id=ids[1] if len(ids) > 1 else None,
        value=verification.value if accepted else item.claim.value,
        unit=ClaimUnit(item.claim.unit),
        period=verification.period or item.claim.period,
        extractor_model=item.extractor_model,
        verifier_result=verification.result,
        created_at=now,
    )
    evidence = scored_evidence(claim, item.document)
    return Checked(item.slot.slot_id, evidence, accepted, verification.reason)
