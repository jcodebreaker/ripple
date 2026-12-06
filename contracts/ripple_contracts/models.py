from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ripple_contracts.dists import Dist
from ripple_contracts.enums import (
    AgentRole,
    AgentState,
    Calendar,
    ClaimUnit,
    DiffField,
    EdgeChange,
    EventSeries,
    EventWindow,
    ExposureBasis,
    ExposureKind,
    GridKind,
    IvSource,
    JudgementFlag,
    LagClass,
    Onset,
    ParamSource,
    PolicySource,
    ResearchMode,
    ReviewStatus,
    RoleClass,
    SeverityBucket,
    SlotKind,
    SlotStatus,
    SourceTier,
    Stage,
    Successor,
    TimelineKind,
    TimingConfidence,
    VerifierResult,
)
from ripple_contracts.judgement import JudgedLink, JudgedSector
from ripple_contracts.refs import EdgeId, SlotRefText
from ripple_contracts.registry import KindId, SpecRegistry

CONTRACT_VERSION = "1.0.0"
PIPELINE_VERSION = "p1.0.0"
JUDGED_PIPELINE_VERSION = "p1.1.0"

Fraction = Annotated[float, Field(ge=0.0, le=1.0)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Entity(Model):
    entity_id: str
    name: str
    short_name: str
    ticker: str
    yf_symbol: str
    alt_yf_symbol: str | None = None
    country: str
    calendar: Calendar
    currency: str
    role: str
    role_class: RoleClass
    is_hub: bool
    founder_led: bool = False
    cik: str | None = None
    aliases: list[str] = []


class MarketState(Model):
    entity_id: str
    as_of: date
    last_close: float
    mcap_usd: float | None
    vol_ewma_annual: float
    idio_vol_daily: float
    beta_market: float
    beta_theme: float
    implied_vol_annual: float
    iv_source: IvSource
    price_source: str


class Document(Model):
    doc_id: str
    url: str
    title: str
    publisher: str
    form_type: str | None = None
    tier: SourceTier
    published_at: date | None
    fetched_at: AwareDatetime
    sha256: str
    storage_path: str


class Claim(Model):
    claim_id: str
    doc_id: str
    span_start: int
    span_end: int
    quote: str
    slot_kind: SlotKind
    subject_id: str
    object_id: str | None = None
    value: float | None = None
    unit: ClaimUnit
    period: str | None = None
    extractor_model: str
    verifier_result: VerifierResult
    created_at: AwareDatetime


class Evidence(Model):
    evidence_id: str
    claim: Claim
    document: Document
    tier_weight: Fraction
    recency: Fraction
    match: Fraction
    origin_key: str
    score: Fraction


class Edge(Model):
    edge_id: str
    src_id: str
    dst_id: str
    type: KindId
    exposure_kind: ExposureKind
    exposure_basis: ExposureBasis
    exposure_mean: Fraction
    exposure_n_eff: float = Field(gt=0.0)
    p_exists: Fraction
    sign_prior: Fraction
    lag_class: LagClass
    period: str
    confidence: Fraction
    tier: SourceTier
    review_status: ReviewStatus = ReviewStatus.AUTO
    inferred: bool
    derivation: str | None = None
    valid_from: date
    valid_to: date | None = None
    recorded_at: AwareDatetime
    superseded_at: AwareDatetime | None = None
    pipeline_version: str
    evidence_ids: list[str] = []

    @property
    def ref(self) -> EdgeId:
        return EdgeId(self.src_id, self.dst_id, self.type)

    @model_validator(mode="after")
    def _id_matches_ends(self) -> "Edge":
        if self.edge_id != str(self.ref):
            raise ValueError(f"edge_id {self.edge_id} does not match {self.ref}")
        return self


class ModelParam(Model):
    name: str
    dist: Dist
    source: ParamSource
    n_obs: int = 0
    note: str
    pipeline_version: str


class EventReaction(Model):
    window: EventWindow
    series: EventSeries
    car_pct: float
    z: float
    sigma_daily: float


class EventRecord(Model):
    event_id: str
    shock_class: KindId
    entity_id: str | None
    yf_symbol: str
    name: str
    event_date: date
    features: dict[str, str]
    magnitude: float | None = None
    source_url: str
    quote: str
    reactions: list[EventReaction] = []


class AnalogueSet(Model):
    event_ids: list[str]


class ActionDef(Model):
    action_id: Literal["hold", "trim", "counter"]
    label: str
    description: str


class PolicyRow(Model):
    bucket: SeverityBucket
    probs: list[Fraction] = Field(min_length=3, max_length=3)
    rationale: str
    precedent: str


class PolicyTable(Model):
    player_id: str
    action_ids: list[str] = Field(min_length=3, max_length=3)
    rows: list[PolicyRow] = Field(min_length=3, max_length=3)
    source: PolicySource
    blend_lambda: Fraction


class Player(Model):
    player_id: str
    name: str
    who: str
    member_ids: list[str]
    sees: str
    actions: list[ActionDef] = Field(min_length=3, max_length=3)
    decision_t_hours: float


class Slot(Model):
    slot_id: str
    kind: SlotKind
    subject_id: str
    label: str
    dist: Dist | None = None
    analogues: AnalogueSet | None = None
    policy: PolicyTable | None = None
    confidence: Fraction
    n_eff: float
    status: SlotStatus
    evidence_ids: list[str] = []
    age_days: int | None = None
    voi: Fraction | None = None
    owner: str | None = None


class AssumptionOption(Model):
    value: str
    label: str


class Assumption(Model):
    key: str
    label: str
    options: list[AssumptionOption]
    value: str


class Shock(Model):
    shock_id: str
    shock_class: KindId
    target_id: str
    question: str
    title: str
    category: str
    onset: Onset
    successor: Successor | None = None
    magnitude: Fraction | None = None
    horizon_days: int = 30
    priced_in_prior: Fraction
    features: dict[str, str]
    assumptions: list[Assumption]
    as_of: date


class GridPoint(Model):
    i: int
    t_hours: float
    kind: GridKind
    us_sessions: int
    label: str | None = None


class SpecNode(Model):
    entity: Entity
    state: MarketState
    hop: int
    via_id: str | None
    lag_class: LagClass
    onset_hours: float


class ScenarioSpec(Model):
    spec_id: str
    spec_version: int
    run_id: str
    shock: Shock
    nodes: list[SpecNode]
    edges: list[Edge]
    slots: list[Slot]
    params: list[ModelParam]
    events: list[EventRecord]
    players: list[Player]
    grid: list[GridPoint]
    registry: SpecRegistry
    pipeline_version: str
    created_at: datetime
    input_hash: str


class TextTemplate(Model):
    text: str
    refs: list[str] = []


class QuantileSeries(Model):
    p05: list[float]
    p10: list[float]
    p25: list[float]
    p50: list[float]
    p75: list[float]
    p90: list[float]
    p95: list[float]


class Band(Model):
    p05: list[float]
    p10: list[float]
    p50: list[float]
    p90: list[float]
    p95: list[float]


class Baseline(Model):
    source: IvSource
    label: str
    implied_vol_annual: float
    half_width_80: list[float]


class Driver(Model):
    slot_id: SlotRefText | None
    label: str
    share: Fraction
    evidence_ids: list[str] = []


class NodeSeries(Model):
    entity_id: str
    name: str
    short_name: str
    ticker: str
    role: str
    hop: int
    via_id: str | None
    lag_class: LagClass
    onset_hours: float
    timing_confidence: TimingConfidence
    effect: QuantileSeries
    total: Band
    baseline: Baseline
    sigma_units_final: float
    prob_down: Fraction
    confidence: Fraction
    confidence_level: Literal[1, 2, 3]
    mcap_usd: float | None
    rank: int
    rank_prev: int | None = None
    drivers: list[Driver]
    why: TextTemplate
    watch: TextTemplate
    flags: list[str] = []


class ActionShare(Model):
    action_id: str
    label: str
    share: Fraction


class PlayerMove(Model):
    t_hours: float
    text: TextTemplate


class PlayerResult(Model):
    player: Player
    policy: PolicyTable
    histogram: list[ActionShare]
    moves: list[PlayerMove]


class Scenario(Model):
    scenario_id: str
    label: str
    action_id: str
    probability: Fraction
    hub_p50_final: float
    node_p50_final: dict[str, float]


class TimelineEvent(Model):
    t_hours: float
    kind: TimelineKind
    text: TextTemplate
    entity_id: str | None = None
    player_id: str | None = None


class Chapter(Model):
    a_hours: float
    b_hours: float
    tag: str
    text: TextTemplate


class SnapshotMeta(Model):
    title: str
    category: str
    horizon_days: int
    clock_label: str
    n_sources: int
    research_mode: ResearchMode
    unfilled_slot_ids: list[str] = []
    flags: list[str] = []


class Snapshot(Model):
    snapshot_id: str
    run_id: str
    version: int
    stage: Stage
    preliminary: bool
    created_at: AwareDatetime
    n_runs: int
    seed: int
    spec_id: str
    spec_hash: str
    pipeline_version: str
    engine_version: str
    contract_version: str
    hub_id: str
    meta: SnapshotMeta
    grid: list[GridPoint]
    nodes: list[NodeSeries]
    players: list[PlayerResult]
    scenarios: list[Scenario]
    timeline: list[TimelineEvent]
    chapters: list[Chapter]


class EvidenceRef(Model):
    evidence_id: str
    quote: str
    url: str
    title: str
    tier: SourceTier
    published_at: date | None


class ValueProvenance(Model):
    value_id: str
    value: float
    unit: Literal["pct", "fraction", "usd"]
    description: str
    drivers: list[Driver]
    evidence: list[EvidenceRef]
    params: list[ModelParam]


class LedgerNode(Model):
    entity_id: str
    us_sessions: int
    total_p05: float
    total_p10: float
    total_p50: float
    total_p90: float
    total_p95: float
    effect_p50: float


class LedgerEntry(Model):
    ledger_id: str
    seq: int
    created_at: AwareDatetime
    run_id: str
    snapshot_id: str
    question: str
    pipeline_version: str
    engine_version: str
    model_ids: dict[str, str]
    model_cutoffs: dict[str, str]
    research_mode: ResearchMode
    spec_hash: str
    seed: int
    nodes: list[LedgerNode]
    branch_probs: dict[str, float]
    resolution_rule: str
    prev_hash: str
    entry_hash: str


class Budget(Model):
    cost_cap_usd: float
    max_agents: int
    max_searches_per_agent: int
    round_deadline_s: float
    max_rounds: int


class RunRequest(Model):
    run_id: str
    question: str
    parent_run_id: str | None = None
    assumption_overrides: dict[str, str] = {}


class RunSummary(Model):
    run_id: str
    question: str
    title: str
    status: Literal["running", "done", "error"]
    stage: Stage | None
    n_runs: int | None
    created_at: datetime
    research_mode: ResearchMode


class SlotStatusItem(Model):
    slot_id: str
    kind: SlotKind
    label: str
    status: SlotStatus
    confidence: Fraction
    voi: Fraction | None
    owner: str | None
    evidence_count: int


class DiffItem(Model):
    entity_id: str
    field: DiffField
    before: float
    after: float
    cause_slot_id: str | None
    cause: TextTemplate


class RunStarted(Model):
    type: Literal["run.started"] = "run.started"
    question: str
    mode: ResearchMode
    parent_run_id: str | None
    budget: Budget


class ShockParsed(Model):
    type: Literal["shock.parsed"] = "shock.parsed"
    shock: Shock
    notes: list[str] = []


class SlotStatusChanged(Model):
    type: Literal["slot.status"] = "slot.status"
    slots: list[SlotStatusItem]


class AgentStatus(Model):
    type: Literal["agent.status"] = "agent.status"
    agent_id: str
    role: AgentRole
    state: AgentState
    round: int
    detail: str
    slot_ids: list[str] = []
    searches_used: int = 0
    cost_usd: float = 0.0


class EvidenceAdded(Model):
    type: Literal["evidence.added"] = "evidence.added"
    slot_id: str
    evidence: Evidence
    accepted: bool
    reason: str | None = None


class EdgeUpdated(Model):
    type: Literal["edge.updated"] = "edge.updated"
    edge: Edge
    change: EdgeChange
    previous_exposure_mean: float | None = None


class PlayerPolicyFilled(Model):
    type: Literal["player.policy"] = "player.policy"
    player_id: str
    policy: PolicyTable


class SimSnapshot(Model):
    type: Literal["sim.snapshot"] = "sim.snapshot"
    snapshot: Snapshot


class SimDiff(Model):
    type: Literal["sim.diff"] = "sim.diff"
    from_version: int
    to_version: int
    changes: list[DiffItem]


class NarrativeDelta(Model):
    type: Literal["narrative.delta"] = "narrative.delta"
    text: TextTemplate


class JudgementAdded(Model):
    type: Literal["judgement.added"] = "judgement.added"
    judgement_set_key: str
    links: list[JudgedLink]
    sector: JudgedSector | None
    flags: list[JudgementFlag] = []


class RunError(Model):
    type: Literal["run.error"] = "run.error"
    code: str
    message: str
    recoverable: bool


class RunDone(Model):
    type: Literal["run.done"] = "run.done"
    final_version: int
    ledger_id: str | None
    cost_usd: float
    duration_s: float
    searches: int
    unfilled_slot_ids: list[str]


EventPayload = Annotated[
    RunStarted
    | ShockParsed
    | SlotStatusChanged
    | AgentStatus
    | EvidenceAdded
    | EdgeUpdated
    | PlayerPolicyFilled
    | SimSnapshot
    | SimDiff
    | NarrativeDelta
    | JudgementAdded
    | RunError
    | RunDone,
    Field(discriminator="type"),
]


class RunEvent(Model):
    run_id: str
    seq: int
    ts: datetime
    event: EventPayload


class Bar(Model):
    symbol: str
    day: date
    close: float
    adj_close: float
    volume: float


class ImpliedVol(Model):
    symbol: str
    as_of: date
    value_annual: float
    source: IvSource


class FilingHit(Model):
    url: str
    title: str
    form_type: str
    cik: str
    filed_at: date
    snippet: str


class AcceptedFiling(FilingHit):
    accepted_at: AwareDatetime


class FilingMeta(Model):
    url: str
    form_type: str
    document_type: str
    registrant_cik: str
    registrant_name: str
    filed: date
    accepted_at: datetime | None = None
    period_of_report: date | None = None


class Subgraph(Model):
    entities: list[Entity]
    edges: list[Edge]
    hops: dict[str, int]
