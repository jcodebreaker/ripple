import hashlib
import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from pydantic import AwareDatetime, Field, model_validator

from ripple_contracts.enums import (
    ChangeSubject,
    ClaimUnit,
    FactBasis,
    Freshness,
    GraphOp,
    ProfileState,
    ReviewStatus,
    SlotKind,
)
from ripple_contracts.hashing import SHORT_ID_LENGTH, canonical_json
from ripple_contracts.models import Edge, Fraction, Model

PROFILE_KINDS = frozenset(k for k in SlotKind if k.value.startswith("profile_"))
GENESIS_HASH = "0" * 64
CHANGE_HASH_EXCLUDED = frozenset({"entry_hash", "change_id"})
MATERIAL_FIELDS = (
    "value",
    "unit",
    "period",
    "object_name",
    "object_entity_id",
    "basis",
    "valid_from",
    "valid_to",
    "review_status",
)
FISCAL_PERIOD = re.compile(r"^(?:FY)?((?:19|20)\d{2})(?:-\d{2}|-Q([1-3]))?$")
ANNUAL_RANK = 4


def name_key(text: str) -> str:
    return " ".join(re.findall(r"[\w&]+", text.casefold()))


def fact_id(entity_id: str, kind: SlotKind, key: str, object_key: str) -> str:
    raw = f"{entity_id}:{kind.value}:{key}:{object_key}"
    return "pf_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:SHORT_ID_LENGTH]


class ProfileFact(Model):
    fact_id: str
    entity_id: str
    kind: SlotKind
    key: str
    object_name: str | None = None
    object_entity_id: str | None = None
    value: float | None = None
    unit: ClaimUnit
    period: str | None = None
    basis: FactBasis
    confidence: Fraction
    evidence_ids: list[str] = Field(default_factory=list)
    derivation: str | None = None
    review_status: ReviewStatus = ReviewStatus.AUTO
    valid_from: date
    valid_to: date | None = None
    recorded_at: AwareDatetime
    superseded_at: AwareDatetime | None = None
    pipeline_version: str

    @property
    def object_key(self) -> str:
        return self.object_entity_id or name_key(self.object_name or "")

    @model_validator(mode="after")
    def _checked(self) -> "ProfileFact":
        if self.kind not in PROFILE_KINDS:
            raise ValueError(f"{self.kind} is not a profile fact kind")
        if self.fact_id != fact_id(self.entity_id, self.kind, self.key, self.object_key):
            raise ValueError(f"fact_id {self.fact_id} does not match its subject")
        if self.value is not None and self.basis != FactBasis.CURATED and not self.evidence_ids:
            raise ValueError("a profile figure needs the evidence it was read from")
        if self.basis == FactBasis.DERIVED and (
            self.derivation is None or len(self.evidence_ids) < 2
        ):
            raise ValueError("a derived figure names its rule and both sources")
        return self


class ProfileStatus(Model):
    entity_id: str
    state: ProfileState
    last_built_at: AwareDatetime | None = None
    last_checked_at: AwareDatetime | None = None
    latest_annual_period: str | None = None
    latest_accession: str | None = None
    pending_filings: int = 0
    failed_filings: dict[str, int] = Field(default_factory=dict)
    note: str | None = None


class EntityProfile(Model):
    entity_id: str
    as_of: AwareDatetime | None
    facts: list[ProfileFact]
    status: ProfileStatus


class GraphChange(Model):
    change_id: str = ""
    seq: int = 0
    at: AwareDatetime
    subject_kind: ChangeSubject
    subject_id: str
    op: GraphOp
    rule_id: str
    from_version: str | None = None
    to_version: str | None = None
    trigger: str
    evidence_ids: list[str] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    note: str = ""
    prev_hash: str = ""
    entry_hash: str = ""


class ReviewItem(Model):
    item_id: str
    kind: str
    subject_id: str
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    created_at: AwareDatetime


class FilingRef(Model):
    accession: str
    url: str
    form_type: str
    filed: date
    period_of_report: date | None = None
    items: list[str] = Field(default_factory=list)


class FilingDocumentRef(Model):
    url: str
    document_type: str
    description: str = ""


class Registrant(Model):
    cik: str
    name: str
    sic: str | None = None
    sic_description: str | None = None
    filings: list[FilingRef] = Field(default_factory=list)


def change_hash(change: GraphChange) -> str:
    payload = change.prev_hash + canonical_json(change, CHANGE_HASH_EXCLUDED)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chain_change(change: GraphChange, seq: int, prev_hash: str) -> GraphChange:
    staged = change.model_copy(update={"seq": seq, "prev_hash": prev_hash})
    digest = change_hash(staged)
    return staged.model_copy(update={"entry_hash": digest, "change_id": "chg_" + digest[:12]})


def chain_valid(changes: Sequence[GraphChange]) -> bool:
    prev_hash = GENESIS_HASH
    for seq, change in enumerate(changes, start=1):
        if change.seq != seq or change.prev_hash != prev_hash:
            return False
        if change.entry_hash != change_hash(change) or change.change_id != (
            "chg_" + change.entry_hash[:12]
        ):
            return False
        prev_hash = change.entry_hash
    return True


def fact_visible(fact: ProfileFact, at: datetime | None) -> bool:
    if at is None:
        return fact.superseded_at is None and fact.valid_to is None
    day = at.date()
    known = fact.recorded_at < at and (fact.superseded_at is None or fact.superseded_at >= at)
    valid = fact.valid_from <= day and (fact.valid_to is None or fact.valid_to > day)
    return known and valid


def fact_replaced_by(existing: ProfileFact, incoming: ProfileFact) -> bool:
    if existing.fact_id != incoming.fact_id or existing.superseded_at is not None:
        return False
    if incoming.valid_to is None:
        return existing.valid_to is None
    return existing.valid_from == incoming.valid_from


def same_fact(stored: ProfileFact, incoming: ProfileFact) -> bool:
    fields = set(MATERIAL_FIELDS)
    return stored.model_dump(include=fields) == incoming.model_dump(include=fields)


def version_key(item: Edge | ProfileFact) -> str:
    subject = item.edge_id if isinstance(item, Edge) else item.fact_id
    return f"{subject}|{item.valid_from.isoformat()}|{item.recorded_at.isoformat()}"


def period_year(period: str | None) -> int | None:
    found = FISCAL_PERIOD.match(period or "")
    return int(found[1]) if found else None


def period_order(period: str | None) -> tuple[int, int] | None:
    found = FISCAL_PERIOD.match(period or "")
    if found is None:
        return None
    return int(found[1]), int(found[2]) if found[2] else ANNUAL_RANK


def is_quarter(period: str | None) -> bool:
    order = period_order(period)
    return order is not None and order[1] < ANNUAL_RANK


def freshness(period: str | None, as_of: date) -> Freshness:
    year = period_year(period)
    if year is None:
        return Freshness.STALE
    behind = (as_of.year - 1) - year
    if behind <= 0:
        return Freshness.FRESH
    return Freshness.AGEING if behind == 1 else Freshness.STALE


def profile_state(status: ProfileStatus | None, now: datetime, stale_days: int) -> ProfileState:
    if status is None or status.last_built_at is None:
        return ProfileState.NEVER_BUILT
    if status.pending_filings or now - status.last_built_at > timedelta(days=stale_days):
        return ProfileState.STALE
    return ProfileState.FRESH
