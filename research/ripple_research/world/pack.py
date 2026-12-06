import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from ripple_contracts.enums import SourceTier
from ripple_contracts.hashing import content_hash
from ripple_contracts.world import (
    W_MAP_VERSION,
    AnalogueEvent,
    CatalogueRow,
    Channel,
    EventType,
    Region,
    VersionKind,
    WMapVersion,
    WorldEvent,
    WorldModel,
    sorted_unique,
)
from ripple_research.world.channels import (
    Applies,
    FactKind,
    Move,
    ShareCategory,
    Why,
    WorldEvidence,
    WorldResearch,
    WorldRole,
)
from ripple_research.world.sources import figures_allowed, world_tier_problem

type PackVersionId = Literal["world-pack-1"]
type Age = Literal["this_week", "this_month", "older", "undated"]

PACK_VERSION: PackVersionId = "world-pack-1"
NUMBER = re.compile(
    r"(?:[$€£¥]\s?)?[-\u2212+]?\d(?:[\d.,:/\u2044]*\d)?(?:\s?%|\s?percent\b|\s?per cent\b)?"
)
NUMBER_WORDS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million billion trillion half third quarter dozen percent double doubled "
    "triple tripled"
)
WORDED = re.compile(r"\b(?:per\s+cent|" + "|".join(NUMBER_WORDS.split()) + r")s?\b", re.IGNORECASE)
MASK = "[number]"
MASK_RUN = re.compile(r"\[number\](?:(?:\s*-\s*|\s+(?:and\s+)?)\[number\])+")
BACKTICK_ESCAPE = "\\u0060"
TABLE_DIGIT_SHARE = 0.30
MAX_PASSAGES = 40
WEEK_DAYS = 7
MONTH_DAYS = 31


def masked(text: str) -> str:
    plain = MASK_RUN.sub(MASK, WORDED.sub(MASK, NUMBER.sub(MASK, text)))
    bare = "".join(c for c in plain if not c.isdigit()).replace("`", BACKTICK_ESCAPE)
    return " ".join(bare.split())


def table_like(text: str) -> bool:
    visible = [c for c in text if not c.isspace()]
    return not visible or sum(c.isdigit() for c in visible) / len(visible) > TABLE_DIGIT_SHARE


def age(published: date | None, as_of: date) -> Age:
    if published is None:
        return "undated"
    days = (as_of - published).days
    if days <= WEEK_DAYS:
        return "this_week"
    return "this_month" if days <= MONTH_DAYS else "older"


class PackVersion(WorldModel):
    version_id: str
    kind: VersionKind
    name: str
    sentence: str
    features: dict[str, str]


class PackChannel(WorldModel):
    channel: Channel
    role: WorldRole
    applies: Applies
    direction: Move
    whys: list[Why] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    cited: bool


class PackPassage(WorldModel):
    evidence_id: str
    tier: SourceTier
    age: Age
    now: bool
    text: str

    @model_validator(mode="after")
    def _tier(self) -> "PackPassage":
        problem = world_tier_problem(self.tier)
        if problem is not None:
            raise ValueError(problem)
        return self


class PackAnalogue(WorldModel):
    event_id: str
    name: str
    event_type: EventType
    features: dict[str, str]


class PackExposure(WorldModel):
    target_id: str
    name: str
    kind: FactKind
    region: str | None
    share: ShareCategory | None
    evidence_ids: list[str] = Field(default_factory=list)


class PackNote(WorldModel):
    text: str
    evidence_ids: list[str]


class ChannelJudgePack(WorldModel):
    pack_version: PackVersionId
    wmap_version: WMapVersion
    event_id: str
    event_type: EventType
    actors: list[str]
    region: Region
    versions: list[PackVersion] = Field(min_length=1)
    channels: list[PackChannel]
    passages: list[PackPassage]
    analogues: list[PackAnalogue]
    exposures: list[PackExposure]
    noted: list[PackNote]
    as_of: date

    @model_validator(mode="after")
    def _checked(self) -> "ChannelJudgePack":
        if not sorted_unique([v.version_id for v in self.versions]):
            raise ValueError("pack versions must be sorted and unique")
        if [c.channel.value for c in self.channels] != sorted(c.value for c in Channel):
            raise ValueError("a pack lists every channel once, sorted")
        shown = [p.evidence_id for p in self.passages]
        if not sorted_unique(shown):
            raise ValueError("pack passages must be sorted and unique")
        if not sorted_unique([a.event_id for a in self.analogues]):
            raise ValueError("pack analogues must be sorted and unique")
        cited = {i for c in self.channels for i in c.evidence_ids}
        cited |= {i for n in self.noted for i in n.evidence_ids}
        if not cited <= set(shown):
            raise ValueError("every cited evidence id has a passage in the pack")
        wires = {p.evidence_id for p in self.passages if not figures_allowed(p.tier)}
        if wires & {i for c in self.channels for i in c.evidence_ids}:
            raise ValueError("a channel never cites a news passage")
        return self

    def channel(self, channel: Channel) -> PackChannel:
        return next(c for c in self.channels if c.channel == channel)


@dataclass(frozen=True)
class ChannelJudgeInput:
    pack: ChannelJudgePack
    pack_hash: str


def world_pack_hash(pack: ChannelJudgePack) -> str:
    return content_hash(pack, frozenset())


def _passage_text(evidence: WorldEvidence) -> str | None:
    for text in (evidence.passage, evidence.quote):
        if not table_like(text):
            return masked(text)
    return None


def _rank(research: WorldResearch) -> dict[str, int]:
    rank: dict[str, int] = {}
    groups = [
        [i for f in research.channels for i in f.evidence_ids],
        research.now_evidence_ids,
        [
            i
            for f in research.facts
            if f.kind is not FactKind.REGIONAL_REVENUE
            for i in f.evidence_ids
        ],
        [i for n in research.noted for i in n.evidence_ids],
    ]
    for level, ids in enumerate(groups):
        for evidence_id in ids:
            rank.setdefault(evidence_id, level)
    return rank


def pack_passages(research: WorldResearch) -> list[PackPassage]:
    now = set(research.now_evidence_ids)
    rank = _rank(research)
    kept: list[PackPassage] = []
    for evidence in research.evidence:
        published = evidence.published_at
        if published is not None and published > research.as_of:
            continue
        text = _passage_text(evidence)
        if text is None:
            continue
        kept.append(
            PackPassage(
                evidence_id=evidence.evidence_id,
                tier=evidence.tier,
                age=age(published, research.as_of),
                now=evidence.evidence_id in now,
                text=text,
            )
        )
    first = sorted(kept, key=lambda p: (rank.get(p.evidence_id, len(rank)), p.evidence_id))
    return sorted(first[:MAX_PASSAGES], key=lambda p: p.evidence_id)


def pack_channels(research: WorldResearch, shown: set[str]) -> list[PackChannel]:
    channels: list[PackChannel] = []
    for finding in research.channels:
        ids = [i for i in finding.evidence_ids if i in shown]
        cited = bool(ids)
        channels.append(
            PackChannel(
                channel=finding.channel,
                role=finding.role,
                applies=finding.applies if cited else "unclear",
                direction=finding.direction if cited else "unclear",
                whys=finding.whys if cited else [],
                evidence_ids=ids,
                cited=cited,
            )
        )
    return channels


def pack_exposures(
    research: WorldResearch, targets: Sequence[CatalogueRow], shown: set[str]
) -> list[PackExposure]:
    names = {t.target_id: t.name for t in targets}
    exposures: list[PackExposure] = []
    for fact in research.facts:
        regional = fact.kind is FactKind.REGIONAL_REVENUE
        ids = [] if regional else [i for i in fact.evidence_ids if i in shown]
        if not regional and not ids:
            continue
        exposures.append(
            PackExposure(
                target_id=fact.target_id,
                name=masked(names.get(fact.target_id, fact.target_id)),
                kind=fact.kind,
                region=fact.region,
                share=fact.share,
                evidence_ids=ids,
            )
        )
    return sorted(exposures, key=lambda e: (e.target_id, e.kind.value, e.region or ""))


def build_channel_pack(
    event: WorldEvent,
    research: WorldResearch,
    analogues: Sequence[AnalogueEvent],
    targets: Sequence[CatalogueRow],
) -> ChannelJudgeInput:
    if research.event_id != event.event_id or research.as_of != event.as_of:
        raise ValueError("the research belongs to another event or as-of day")
    passages = pack_passages(research)
    shown = {p.evidence_id for p in passages}
    noted = [
        PackNote(text=masked(n.text), evidence_ids=[i for i in n.evidence_ids if i in shown])
        for n in sorted(research.noted, key=lambda n: (n.text, n.evidence_ids))
    ]
    pack = ChannelJudgePack(
        pack_version=PACK_VERSION,
        wmap_version=W_MAP_VERSION,
        event_id=event.event_id,
        event_type=event.event_type,
        actors=list(event.actors),
        region=event.region,
        versions=[
            PackVersion(
                version_id=v.version_id,
                kind=v.kind,
                name=masked(v.name),
                sentence=masked(v.sentence),
                features=dict(sorted(v.features.items())),
            )
            for v in sorted(event.versions, key=lambda v: v.version_id)
        ],
        channels=pack_channels(research, shown),
        passages=passages,
        analogues=[
            PackAnalogue(
                event_id=a.event_id,
                name=masked(a.name),
                event_type=a.event_type,
                features=dict(sorted(a.features.items())),
            )
            for a in sorted(analogues, key=lambda a: a.event_id)
            if a.first_session < event.as_of
        ],
        exposures=pack_exposures(research, targets, shown),
        noted=[n for n in noted if n.evidence_ids],
        as_of=event.as_of,
    )
    return ChannelJudgeInput(pack, world_pack_hash(pack))
