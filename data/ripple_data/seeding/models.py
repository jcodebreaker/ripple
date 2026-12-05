from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from ripple_contracts.enums import (
    ClaimUnit,
    EdgeType,
    ExposureBasis,
    ShockClass,
    SlotKind,
    SourceTier,
)
from ripple_contracts.models import EventRecord


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SeedTable(Strict):
    header: str
    row: str
    columns: list[str]


class SeedClaim(Strict):
    doc_url: str
    quote: str
    value: float | None = None
    unit: ClaimUnit
    period: str | None = None
    subject_id: str
    object_id: str | None = None
    slot_kind: SlotKind
    table: SeedTable | None = None


class SeedEdge(Strict):
    edge_id: str
    src_id: str
    dst_id: str
    type: EdgeType
    exposure_basis: ExposureBasis
    exposure_mean: float
    exposure_n_eff: float | None = None
    p_exists: float | None = None
    prior: str | None = None
    inferred: bool
    derivation: str | None = None
    period: str
    valid_from: date
    valid_to: date | None = None
    tier: SourceTier
    recorded_at: datetime
    claims: list[SeedClaim]


class SeedSource(Strict):
    url: str
    title: str
    publisher: str
    form_type: str | None = None
    tier: SourceTier
    published_at: date | None = None


class PriorRow(Strict):
    key: str
    situation: str
    exposure_mean: float | None
    exposure_n_eff: float
    p_exists_min: float
    p_exists_max: float


class PriorTable(Strict):
    description: str
    disclosed_p_exists: float
    rows: list[PriorRow]

    def row(self, key: str | None) -> PriorRow | None:
        return next((r for r in self.rows if r.key == key), None)


class SeedEvent(Strict):
    event_id: str
    shock_class: ShockClass
    entity_id: str | None
    yf_symbol: str
    name: str
    event_date: date
    features: dict[str, str]
    magnitude: float | None = None
    source_url: str
    quote: str
    notes: str | None = None

    def record(self) -> EventRecord:
        return EventRecord(**self.model_dump(exclude={"notes"}))
