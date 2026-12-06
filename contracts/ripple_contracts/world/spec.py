import copy
import hashlib
import math
from collections.abc import Sequence
from datetime import date, datetime

from pydantic import Field, model_validator

from ripple_contracts.enums import Stage
from ripple_contracts.hashing import SHORT_ID_LENGTH, _drop, canonical_text, content_hash
from ripple_contracts.models import Assumption
from ripple_contracts.world.base import (
    Label,
    Name,
    Sha256,
    WorldModel,
    latest_date,
    require,
    sorted_unique,
)
from ripple_contracts.world.library import (
    AnalogueEvent,
    CatalogueRow,
    ChannelMove,
    ChannelPrior,
    EntityRecord,
    Sensitivity,
)
from ripple_contracts.world.rules import (
    RecordRule,
    feature_mismatches,
    match_weight,
    record_weight,
)
from ripple_contracts.world.vocab import (
    ACTOR,
    CHANNEL_UNIT,
    Channel,
    ChannelUnit,
    EventType,
    Region,
    Ring,
    Scope,
    SelectionReason,
    VersionKind,
    features_problem,
)
from ripple_contracts.world.wmap import W_MAP_SHA256, ChannelJudgement, WMapVersion

WORLD_EVENT_PREFIX = "wev_"
WORLD_EVENT_ID_PATTERN = r"^(wev_[0-9a-f]{16})?$"
WORLD_EVENT_ID_EXCLUDED = frozenset({"event_id"})
WEIGHT_TOLERANCE = 1e-12
WORLD_SPEC_HASH_EXCLUDED = (
    "spec_id",
    "spec_version",
    "run_id",
    "created_at",
    "input_hash",
    "event.event_id",
    "event.question",
    "event.title",
    "event.features",
    "event.scope_hint",
    "event.named_targets",
    "event.versions",
    "event.assumptions",
    "version.name",
    "version.sentence",
    "analogues.*.name",
    "analogues.*.source_url",
    "analogues.*.publisher",
    "analogues.*.quote",
    "judgements.*.rationale",
    "targets.*.row.name",
    "selection",
)


class VersionRef(WorldModel):
    version_id: Name
    kind: VersionKind
    name: Label
    sentence: Label
    features: dict[str, str]


class WorldEvent(WorldModel):
    event_id: str = Field(pattern=WORLD_EVENT_ID_PATTERN)
    event_type: EventType
    actors: list[str]
    region: Region
    features: dict[str, str]
    question: str
    title: Label
    scope_hint: Scope
    named_targets: list[Name] = Field(default_factory=list)
    versions: list[VersionRef] = Field(min_length=1)
    assumptions: list[Assumption] = Field(default_factory=list)
    as_of: date

    @model_validator(mode="after")
    def _checked(self) -> "WorldEvent":
        require(sorted_unique(self.actors), "actors must be sorted and unique")
        bad = [a for a in self.actors if ACTOR.fullmatch(a) is None]
        require(not bad, f"actors are ISO country codes: {bad}")
        problem = features_problem(self.event_type, self.features)
        require(problem is None, problem or "")
        require(sorted_unique(self.named_targets), "named targets must be sorted and unique")
        ids = [v.version_id for v in self.versions]
        require(sorted_unique(ids), "versions must be sorted by version id and unique")
        kinds = [v.kind for v in self.versions]
        require(len(set(kinds)) == len(kinds), "each version kind appears once")
        yours = [v for v in self.versions if v.kind is VersionKind.YOURS]
        require(len(yours) == 1, "an event has exactly one version of yours")
        require(yours[0].features == self.features, "your version carries the event's features")
        for version in self.versions:
            problem = features_problem(self.event_type, version.features)
            require(problem is None, problem or "")
        keys = [a.key for a in self.assumptions]
        require(len(set(keys)) == len(keys), "assumption keys must be unique")
        return self

    def version(self, version_id: str) -> VersionRef:
        found = next((v for v in self.versions if v.version_id == version_id), None)
        if found is None:
            raise KeyError(version_id)
        return found


def world_event_id(event: WorldEvent) -> str:
    digest = content_hash(event, WORLD_EVENT_ID_EXCLUDED)
    return f"{WORLD_EVENT_PREFIX}{digest[:SHORT_ID_LENGTH]}"


def with_event_id(event: WorldEvent) -> WorldEvent:
    return event.model_copy(update={"event_id": world_event_id(event)})


class SelectionKept(WorldModel):
    target_id: Name
    reason: SelectionReason
    score: float = Field(ge=0.0, allow_inf_nan=False)
    channel_score: float = Field(ge=0.0, allow_inf_nan=False)
    record_score: float = Field(ge=0.0, allow_inf_nan=False)
    record_weight: float = Field(ge=0.0, le=1.0)


class ExposureFactRef(WorldModel):
    target_id: Name
    reason: Name


class SelectionLeftOut(WorldModel):
    target_id: Name
    score: float = Field(ge=0.0, allow_inf_nan=False)


class SelectionReport(WorldModel):
    considered: int = Field(ge=0)
    budget_groups: int = Field(ge=0)
    budget_stocks: int = Field(ge=0)
    budget_shared: int = Field(default=0, ge=0)
    kept: list[SelectionKept]
    left_out: list[SelectionLeftOut] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "SelectionReport":
        kept = [k.target_id for k in self.kept]
        out = [k.target_id for k in self.left_out]
        require(sorted_unique(kept), "kept targets must be sorted by target id and unique")
        require(sorted_unique(out), "left-out targets must be sorted by target id and unique")
        require(not set(kept) & set(out), "a target is either kept or left out")
        require(self.considered >= len(kept) + len(out), "considered counts every row looked at")
        return self


def _yield_row(channel: Channel | None) -> bool:
    return channel is not None and CHANNEL_UNIT[channel] is ChannelUnit.YIELD_CHANGE


class WorldTarget(WorldModel):
    row: CatalogueRow
    sensitivity: Sensitivity
    record: EntityRecord
    record_weight: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _same_target(self) -> "WorldTarget":
        ids = {self.row.target_id, self.sensitivity.target_id, self.record.target_id}
        require(len(ids) == 1, "row, sensitivity and record must name one target")
        own = self.row.ring is Ring.MARKET or _yield_row(self.row.yardstick_for)
        require(
            own == (self.record.market_id is None),
            "only ring zero and yield rows have no market_id",
        )
        return self

    @property
    def target_id(self) -> str:
        return self.row.target_id


class WorldSpec(WorldModel):
    spec_id: str
    spec_version: int = Field(ge=1)
    run_id: str
    event: WorldEvent
    version: VersionRef
    analogues: list[AnalogueEvent]
    channel_moves: list[ChannelMove]
    channel_priors: list[ChannelPrior]
    judgements: list[ChannelJudgement]
    targets: list[WorldTarget] = Field(min_length=1)
    record_rule: RecordRule
    catalogue_version: Name
    library_version: Name
    wmap_version: WMapVersion
    wmap_sha256: Sha256
    registry_version: Name
    registry_sha256: Sha256
    selection: SelectionReport
    pipeline_version: str
    created_at: datetime
    input_hash: str

    @property
    def as_of(self) -> date:
        return self.event.as_of

    @model_validator(mode="after")
    def _checked(self) -> "WorldSpec":
        known = {v.version_id: v for v in self.event.versions}
        require(known.get(self.version.version_id) == self.version, "unknown version")
        require(self.wmap_sha256 == W_MAP_SHA256, "the spec must carry the frozen W-MAP")
        self._check_history()
        self._check_judgements()
        self._check_targets()
        latest = latest_date(self)
        require(latest is None or latest <= self.as_of, "no date may fall after the as-of day")
        return self

    def _check_history(self) -> None:
        ids = [a.event_id for a in self.analogues]
        require(sorted_unique(ids), "analogues must be sorted by event id and unique")
        late = [a.event_id for a in self.analogues if a.first_session >= self.as_of]
        require(not late, f"analogue events must start before the as-of day: {late}")
        keys = [(m.event_id, m.channel.value) for m in self.channel_moves]
        require(sorted_unique(keys), "channel moves must be sorted by event and channel, unique")
        priors = [p.channel.value for p in self.channel_priors]
        require(priors == sorted(c.value for c in Channel), "one channel prior per channel, sorted")
        events = {a.event_id: a for a in self.analogues}
        stray = [m.event_id for m in self.channel_moves if m.event_id not in events]
        require(not stray, f"channel moves must belong to analogue events: {stray}")
        for move in self.channel_moves:
            event = events[move.event_id]
            where = f"{move.event_id} {move.channel}"
            ok = move.end_session > event.first_session
            require(ok, f"a move window must end after its first session: {where}")
            listed = move.symbol in event.yardsticks_available
            require(listed, f"a move's yardstick must be available at the event: {where}")

    def _check_judgements(self) -> None:
        channels = [j.channel.value for j in self.judgements]
        require(channels == sorted(c.value for c in Channel), "one judgement per channel, sorted")
        others = [j for j in self.judgements if j.version_id != self.version.version_id]
        require(not others, "judgements must belong to this spec's version")

    def _check_targets(self) -> None:
        ids = [t.target_id for t in self.targets]
        require(sorted_unique(ids), "targets must be sorted by target id and unique")
        kept = [k.target_id for k in self.selection.kept]
        require(kept == ids, "the selection report keeps exactly the spec's targets")
        for target, row in zip(self.targets, self.selection.kept, strict=True):
            self._check_target(target)
            same = row.record_weight == target.record_weight
            require(same, f"selection and spec disagree on {target.target_id}'s record weight")

    def _check_target(self, target: "WorldTarget") -> None:
        starts = {a.event_id: a.first_session for a in self.analogues}
        entries = target.record.entries
        stray = [e.event_id for e in entries if e.event_id not in starts]
        require(not stray, f"record entries must belong to analogue events: {stray}")
        early = [e.event_id for e in entries if e.end_session <= starts[e.event_id]]
        require(not early, f"a record window must end after its first session: {early}")
        expected = record_weight(version_matches(self, target), self.record_rule)
        ok = math.isclose(target.record_weight, expected, rel_tol=0.0, abs_tol=WEIGHT_TOLERANCE)
        require(ok, f"record weight of {target.target_id} does not follow the record rule")


def analogue_match(spec: WorldSpec, event: AnalogueEvent) -> float:
    version = spec.version
    mismatches = feature_mismatches(
        spec.event.event_type, version.features, event.event_type, event.features
    )
    return match_weight(mismatches, spec.record_rule.gamma)


def version_matches(spec: WorldSpec, target: WorldTarget) -> list[float]:
    by_id = {a.event_id: a for a in spec.analogues}
    return [analogue_match(spec, by_id[e.event_id]) for e in target.record.entries]


def _signed_zero(node: object) -> object:
    if isinstance(node, float):
        return 0.0 if node == 0.0 else node
    if isinstance(node, dict):
        return {key: _signed_zero(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_signed_zero(value) for value in node]
    return node


def world_data_hash(data: dict[str, object]) -> str:
    plain = _signed_zero(copy.deepcopy(data))
    for path in WORLD_SPEC_HASH_EXCLUDED:
        _drop(plain, tuple(path.split(".")))
    return hashlib.sha256(canonical_text(plain).encode("utf-8")).hexdigest()


def world_spec_hash(spec: WorldSpec) -> str:
    return world_data_hash(spec.model_dump(mode="json"))


def with_world_hash(spec: WorldSpec) -> WorldSpec:
    return spec.model_copy(update={"input_hash": world_spec_hash(spec)})


def world_seed(spec_hash: str, stage: Stage | str, n_runs: int) -> int:
    digest = hashlib.sha256(f"{spec_hash}:{stage}:{n_runs}".encode()).hexdigest()
    return int(digest[:15], 16)


def run_key(spec_hashes: Sequence[str]) -> str:
    return hashlib.sha256(canonical_text(sorted(spec_hashes)).encode("utf-8")).hexdigest()
