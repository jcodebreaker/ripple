from dataclasses import dataclass
from datetime import date, datetime

from ripple_contracts.enums import ClaimUnit, FactBasis, SlotKind, VerifierResult
from ripple_contracts.evidence import confidence, scored_evidence
from ripple_contracts.hashing import claim_id
from ripple_contracts.models import PIPELINE_VERSION, Claim, Document
from ripple_contracts.profile import ProfileFact, fact_id, is_quarter, name_key

QUARTERLY_SCOPE = "quarterly:"
CODE_XBRL = "code:xbrl"
CODE_EXHIBIT = "code:exhibit"
CODE_TEMPLATE = "code:template"
CODE_REGISTRY = "code:registrant"
CURATED_CONFIDENCE = 0.98


@dataclass(frozen=True)
class Source:
    document: Document
    text: str
    owner_id: str
    period: str
    valid_from: date
    trigger: str


@dataclass(frozen=True)
class Subject:
    kind: SlotKind
    key: str
    object_name: str | None = None
    object_entity_id: str | None = None


@dataclass(frozen=True)
class Read:
    fact: ProfileFact
    claims: tuple[Claim, ...]


def scoped(source: Source, key: str) -> str:
    return QUARTERLY_SCOPE + key if is_quarter(source.period) else key


def slot_id(owner_id: str, subject: Subject) -> str:
    return f"profile:{owner_id}:{subject.kind.value}:{subject.key}"


def quoted(
    source: Source,
    subject: Subject,
    span: tuple[int, int],
    extractor: str,
    value: float | None = None,
) -> Claim:
    quote = source.text[span[0] : span[1]]
    return Claim(
        claim_id=claim_id(source.document.doc_id, span, slot_id(source.owner_id, subject), quote),
        doc_id=source.document.doc_id,
        span_start=span[0],
        span_end=span[1],
        quote=quote,
        slot_kind=subject.kind,
        subject_id=source.owner_id,
        object_id=subject.object_entity_id,
        value=value,
        unit=ClaimUnit.TEXT if value is None else ClaimUnit.FRACTION,
        period=source.period,
        extractor_model=extractor,
        verifier_result=VerifierResult.EXACT,
        created_at=source.document.fetched_at,
    )


@dataclass(frozen=True)
class Reading:
    value: float | None
    basis: FactBasis
    claims: tuple[Claim, ...]
    derivation: str | None = None


def read_fact(source: Source, subject: Subject, reading: Reading, now: datetime) -> Read:
    documents = {source.document.doc_id: source.document}
    scored = [scored_evidence(c, documents[c.doc_id]) for c in reading.claims]
    object_key = subject.object_entity_id or name_key(subject.object_name or "")
    fact = ProfileFact(
        fact_id=fact_id(source.owner_id, subject.kind, subject.key, object_key),
        entity_id=source.owner_id,
        kind=subject.kind,
        key=subject.key,
        object_name=subject.object_name,
        object_entity_id=subject.object_entity_id,
        value=reading.value,
        unit=ClaimUnit.TEXT if reading.value is None else ClaimUnit.FRACTION,
        period=source.period,
        basis=reading.basis,
        confidence=confidence(scored) if scored else CURATED_CONFIDENCE,
        evidence_ids=sorted({c.claim_id for c in reading.claims}),
        derivation=reading.derivation,
        valid_from=source.valid_from,
        recorded_at=now,
        pipeline_version=PIPELINE_VERSION,
    )
    return Read(fact, reading.claims)


def curated_fact(
    owner_id: str,
    subject: Subject,
    valid_from: date,
    now: datetime,
    derivation: str,
    basis: FactBasis = FactBasis.CURATED,
) -> ProfileFact:
    object_key = subject.object_entity_id or name_key(subject.object_name or "")
    return ProfileFact(
        fact_id=fact_id(owner_id, subject.kind, subject.key, object_key),
        entity_id=owner_id,
        kind=subject.kind,
        key=subject.key,
        object_name=subject.object_name,
        object_entity_id=subject.object_entity_id,
        unit=ClaimUnit.TEXT,
        basis=basis,
        confidence=CURATED_CONFIDENCE,
        derivation=derivation,
        valid_from=valid_from,
        recorded_at=now,
        pipeline_version=PIPELINE_VERSION,
    )
