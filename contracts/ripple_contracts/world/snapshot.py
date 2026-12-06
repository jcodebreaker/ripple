from datetime import date
from itertools import pairwise
from typing import Literal

from pydantic import Field, model_validator

from ripple_contracts.models import Band
from ripple_contracts.world.base import (
    Label,
    Name,
    Number,
    Sha256,
    Share,
    WorldModel,
    latest_date,
    rationale_ok,
    require,
    sorted_unique,
)
from ripple_contracts.world.rules import NewsReading
from ripple_contracts.world.spec import SelectionReport, WorldEvent
from ripple_contracts.world.vocab import (
    Basis,
    CatalogueKind,
    Channel,
    ChannelDirection,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    Ring,
    Spread,
    VersionKind,
)


def _band_ok(band: Band) -> bool:
    columns = [band.p05, band.p10, band.p50, band.p90, band.p95]
    single = all(len(c) == 1 for c in columns)
    return single and all(a[0] <= b[0] for a, b in pairwise(columns))


class WorldMove(WorldModel):
    h1: Band
    h5: Band
    h20: Band

    @model_validator(mode="after")
    def _bands(self) -> "WorldMove":
        ok = all(_band_ok(b) for b in (self.h1, self.h5, self.h20))
        require(ok, "a world band holds one ordered value per quantile")
        return self


class Method(WorldModel):
    text: Label
    n_analogues: dict[str, int]


class ChannelView(WorldModel):
    channel: Channel
    reach: ChannelReach
    direction: ChannelDirection
    strength: ChannelStrength
    timing: ChannelTiming | None
    confidence: Confidence
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)
    analogue_event_ids: list[Name] = Field(default_factory=list)
    n_eff: float = Field(ge=0.0, allow_inf_nan=False)
    move: WorldMove

    @model_validator(mode="after")
    def _checked(self) -> "ChannelView":
        require(rationale_ok(self.rationale), "a rationale has no digits, symbols or links")
        require(sorted_unique(self.evidence_ids), "evidence ids must be sorted and unique")
        require(sorted_unique(self.analogue_event_ids), "analogue ids must be sorted and unique")
        return self


class RecordEventView(WorldModel):
    event_id: Name
    match: Share
    h1: Number
    h5: Number
    h20: Number


class RecordView(WorldModel):
    weight: Share
    n_events: int = Field(ge=0)
    same_direction_share: Share
    events: list[RecordEventView] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ordered(self) -> "RecordView":
        ids = [e.event_id for e in self.events]
        require(sorted_unique(ids), "record events must be sorted by event id and unique")
        require(len(ids) <= self.n_events, "a record lists at most its own events")
        return self


class FactView(WorldModel):
    text: Label
    evidence_id: str


class TargetView(WorldModel):
    target_id: Name
    kind: CatalogueKind
    ring: Ring
    name: Label
    rank: int = Field(ge=1)
    exposure_score: float = Field(ge=0.0, allow_inf_nan=False)
    basis: Basis
    top_channels: list[Channel] = Field(default_factory=list)
    facts: list[FactView] = Field(default_factory=list)
    move: WorldMove
    record: RecordView
    newly_added: bool = False
    watch_list: list[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "TargetView":
        channels = self.top_channels
        require(len(set(channels)) == len(channels), "top channels must be unique")
        require(sorted_unique(self.watch_list), "watch list must be sorted and unique")
        return self


class VersionView(WorldModel):
    version_id: Name
    kind: VersionKind
    name: Label
    sentence: Label
    features: dict[str, str]
    spec_hash: Sha256
    converged: bool
    channels: list[ChannelView]
    targets: list[TargetView]

    @model_validator(mode="after")
    def _checked(self) -> "VersionView":
        channels = [c.channel.value for c in self.channels]
        require(sorted_unique(channels), "channels must be sorted and unique")
        ids = [t.target_id for t in self.targets]
        require(sorted_unique(ids), "targets must be sorted by target id and unique")
        ranks = sorted(t.rank for t in self.targets)
        require(ranks == list(range(1, len(ranks) + 1)), "ranks run from one without gaps")
        return self


class AcrossVersions(WorldModel):
    target_id: Name
    spread: Spread


class NotedChannel(WorldModel):
    text: Label
    evidence_ids: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> "NotedChannel":
        require(sorted_unique(self.evidence_ids), "evidence ids must be sorted and unique")
        return self


class WorldSnapshot(WorldModel):
    kind: Literal["world"] = "world"
    event: WorldEvent
    method: Method
    as_of: date
    cost_usd: float = Field(ge=0.0, allow_inf_nan=False)
    news_reading: NewsReading
    versions: list[VersionView] = Field(min_length=1)
    across_versions: list[AcrossVersions] = Field(default_factory=list)
    noted_channels: list[NotedChannel] = Field(default_factory=list)
    selection: SelectionReport

    @model_validator(mode="after")
    def _checked(self) -> "WorldSnapshot":
        require(self.as_of == self.event.as_of, "the snapshot's as-of is the event's")
        ids = [v.version_id for v in self.versions]
        require(sorted_unique(ids), "versions must be sorted by version id and unique")
        known = {v.version_id: v for v in self.event.versions}
        unknown = [v.version_id for v in self.versions if v.version_id not in known]
        require(not unknown, f"versions must be versions of the event: {unknown}")
        require(sorted(self.method.n_analogues) == ids, "the method counts every version")
        news = [c.version_id for c in self.news_reading.per_version]
        require(set(news) <= set(ids), "the news reading covers this snapshot's versions only")
        across = [a.target_id for a in self.across_versions]
        require(sorted_unique(across), "spreads must be sorted by target id and unique")
        latest = latest_date(self)
        require(latest is None or latest <= self.as_of, "no date may fall after the as-of day")
        return self
