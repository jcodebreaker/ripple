import hashlib
import math
import statistics
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    LogNormal,
    LogNormalParams,
    Normal,
    NormalParams,
)
from ripple_contracts.enums import (
    Calendar,
    Direction,
    DistKind,
    ExposureBasis,
    JudgeConfidence,
    JudgedTiming,
    JudgementFlag,
    LagClass,
    Mechanism,
    PackMode,
    Reach,
    SectorCall,
    SectorStrength,
    SourceTier,
    Strength,
)
from ripple_contracts.hashing import canonical_json, canonical_text, content_hash
from ripple_contracts.registry import KindId

J_MAP_VERSION = "jmap-1"
J_MAP_SHA256 = "cc7329a4913f29778eaadd87021545b7698030913b88d22313a063b10ac263fc"
JUDGEMENT_KEY_PREFIX = "jdg_"
KEY_LENGTH = 16
SEAL_GENESIS = "0" * 64
RECENTRE_MIN_LINKS = 8

REACH_TARGET: Mapping[Reach, float] = MappingProxyType(
    {Reach.NO: 0.05, Reach.UNLIKELY: 0.30, Reach.POSSIBLE: 0.70, Reach.YES: 1.00}
)
STRENGTH_TARGET: Mapping[Strength, float] = MappingProxyType(
    {
        Strength.MUCH_WEAKER: 0.25,
        Strength.WEAKER: 0.50,
        Strength.TYPICAL: 1.00,
        Strength.STRONGER: 2.00,
        Strength.MUCH_STRONGER: 4.00,
    }
)
CONFIDENCE_WEIGHT: Mapping[JudgeConfidence, float] = MappingProxyType(
    {JudgeConfidence.LOW: 0.40, JudgeConfidence.MEDIUM: 0.75, JudgeConfidence.HIGH: 1.00}
)
GAIN_SIGMA: Mapping[JudgeConfidence, float] = MappingProxyType(
    {JudgeConfidence.LOW: 0.80, JudgeConfidence.MEDIUM: 0.50, JudgeConfidence.HIGH: 0.25}
)
SLOT_CONFIDENCE: Mapping[JudgeConfidence, float] = MappingProxyType(
    {JudgeConfidence.LOW: 0.40, JudgeConfidence.MEDIUM: 0.60, JudgeConfidence.HIGH: 0.80}
)
SIGN_CERTAINTY = 0.94
TIMING_LAG: Mapping[JudgedTiming, LagClass] = MappingProxyType(
    {
        JudgedTiming.SAME_SESSION: LagClass.IMMEDIATE,
        JudgedTiming.NEXT_SESSION: LagClass.NEXT_SESSION,
        JudgedTiming.GRADUAL: LagClass.DRIFT,
    }
)
NOT_IMMEDIATE: frozenset[Calendar] = frozenset({Calendar.TW, Calendar.KR, Calendar.JP})
SECTOR_DIRECTION: Mapping[SectorCall, float] = MappingProxyType(
    {SectorCall.WITH_HUB: 1.0, SectorCall.AGAINST_HUB: -1.0, SectorCall.NONE: 0.0}
)
SECTOR_STRENGTH: Mapping[SectorStrength, float] = MappingProxyType(
    {SectorStrength.WEAKER: 0.5, SectorStrength.TYPICAL: 1.0, SectorStrength.STRONGER: 1.5}
)
THEME_SIGMA: Mapping[JudgeConfidence, float] = MappingProxyType(
    {JudgeConfidence.LOW: 0.50, JudgeConfidence.MEDIUM: 0.30, JudgeConfidence.HIGH: 0.15}
)
STRENGTH_ORDER: tuple[Strength, ...] = tuple(Strength)

type SignRule = Literal["same", "from_input"]
type BaselineSign = Literal[1, -1]
Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ShockPassage(_Record):
    passage_id: str
    text: str
    doc_id: str | None = None
    span_start: int | None = None
    span_end: int | None = None


class PackEvidence(_Record):
    evidence_id: str
    quote: str
    tier: SourceTier
    published_at: date | None
    has_value: bool


class PackEdge(_Record):
    edge_id: str
    src_id: str
    dst_id: str
    src_name: str
    dst_name: str
    type: KindId
    exposure_basis: ExposureBasis
    size_label: str
    dst_role: str
    dst_calendar: Calendar
    evidence: list[PackEvidence] = []


class JudgePack(_Record):
    schema_version: str
    map_version: str
    mode: PackMode
    hub_id: str
    hub_name: str
    hub_direction: Literal["up", "down"] | None
    shock_class: KindId | None
    passages: list[ShockPassage]
    edges: list[PackEdge]
    as_of: date


class LinkJudgement(_Record):
    edge_id: str
    reach: Reach
    direction: Direction
    strength: Strength
    timing: JudgedTiming | None
    confidence: JudgeConfidence
    mechanism: Mechanism
    rationale: str
    link_evidence_ids: list[str] = []
    passage_ids: list[str] = []


class SectorJudgement(_Record):
    call: SectorCall
    strength: SectorStrength
    confidence: JudgeConfidence
    rationale: str
    passage_ids: list[str] = []


class LinkEffect(_Record):
    p_reach: float = Field(gt=0.0, le=1.0)
    p_same: Probability | None
    gain_mean: float = Field(gt=0.0)
    gain_sigma: float = Field(ge=0.0)
    lag_class: LagClass | None
    weight: Probability


class ThemeEffect(_Record):
    mean: float
    sigma: float = Field(ge=0.0)
    weight: Probability


class JudgedLink(_Record):
    judgement: LinkJudgement
    samples: list[LinkJudgement] = []
    flags: list[JudgementFlag] = []
    effect: LinkEffect


class JudgedSector(_Record):
    judgement: SectorJudgement
    samples: list[SectorJudgement] = []
    flags: list[JudgementFlag] = []
    effect: ThemeEffect


class JudgeManifest(_Record):
    model: str
    effort: str
    samples: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    max_tokens: int = Field(ge=1)
    prompt_sha256: str
    schema_version: str
    map_version: str
    pack_rules_version: str


class JudgementSet(_Record):
    key: str
    pack_hash: str
    manifest: JudgeManifest
    links: list[JudgedLink]
    sector: JudgedSector | None
    flags: list[JudgementFlag] = []
    served_models: list[str] = []
    created_at: AwareDatetime
    cost_usd: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _key_matches(self) -> "JudgementSet":
        if self.key != judgement_key(self.pack_hash, self.manifest):
            raise ValueError(f"judgement set key {self.key} does not match its pack and manifest")
        return self


class FreezeManifest(_Record):
    registration: str
    registered_at: AwareDatetime
    judge: JudgeManifest
    forms: list[str]
    max_doc_chars: int = Field(ge=1)
    max_docs: int = Field(ge=1)
    max_evidence_per_link: int = Field(ge=1)
    seed: int


class SealedJudgement(_Record):
    hub_id: str
    day: date
    pack: JudgePack
    judgement_set: JudgementSet
    manifest_hash: str
    model_created_at: AwareDatetime | None
    sealed_at: AwareDatetime
    prev_hash: str
    seal_hash: str


def _plain[K: StrEnum](table: Mapping[K, object]) -> dict[str, object]:
    return {key.value: value for key, value in table.items()}


def jmap_tables() -> dict[str, dict[str, object]]:
    return {
        "reach_target": _plain(REACH_TARGET),
        "strength_target": _plain(STRENGTH_TARGET),
        "confidence_weight": _plain(CONFIDENCE_WEIGHT),
        "gain_sigma": _plain(GAIN_SIGMA),
        "slot_confidence": _plain(SLOT_CONFIDENCE),
        "sign_certainty": {"value": SIGN_CERTAINTY},
        "timing_lag": {key.value: lag.value for key, lag in TIMING_LAG.items()},
        "not_immediate": {c.value: True for c in sorted(NOT_IMMEDIATE)},
        "sector_direction": _plain(SECTOR_DIRECTION),
        "sector_strength": _plain(SECTOR_STRENGTH),
        "theme_sigma": _plain(THEME_SIGMA),
        "recentre_min_links": {"value": RECENTRE_MIN_LINKS},
    }


def jmap_sha256() -> str:
    return hashlib.sha256(canonical_text(jmap_tables()).encode("utf-8")).hexdigest()


def judged_lag(timing: JudgedTiming, calendar: Calendar) -> LagClass:
    lag = TIMING_LAG[timing]
    if lag is LagClass.IMMEDIATE and calendar in NOT_IMMEDIATE:
        return LagClass.NEXT_SESSION
    return lag


def _p_same(direction: Direction, sign_rule: SignRule, weight: float) -> float | None:
    if direction is Direction.OPPOSITE:
        return 0.5 - 0.5 * weight * SIGN_CERTAINTY
    if direction is Direction.SAME and sign_rule == "from_input":
        return 0.5 + 0.5 * weight * SIGN_CERTAINTY
    return None


def link_effect(judgement: LinkJudgement, sign_rule: SignRule, calendar: Calendar) -> LinkEffect:
    weight = CONFIDENCE_WEIGHT[judgement.confidence]
    reach = REACH_TARGET[judgement.reach]
    timing = judgement.timing
    return LinkEffect(
        p_reach=reach + (1.0 - weight) * (1.0 - reach),
        p_same=_p_same(judgement.direction, sign_rule, weight),
        gain_mean=math.pow(STRENGTH_TARGET[judgement.strength], weight),
        gain_sigma=GAIN_SIGMA[judgement.confidence],
        lag_class=None if timing is None else judged_lag(timing, calendar),
        weight=weight,
    )


def neutral_link_judgement(edge_id: str, rationale: str) -> LinkJudgement:
    return LinkJudgement(
        edge_id=edge_id,
        reach=Reach.YES,
        direction=Direction.UNCLEAR,
        strength=Strength.TYPICAL,
        timing=None,
        confidence=JudgeConfidence.LOW,
        mechanism=Mechanism.MIXED,
        rationale=rationale,
    )


def neutral_link_effect() -> LinkEffect:
    return LinkEffect(
        p_reach=1.0, p_same=None, gain_mean=1.0, gain_sigma=0.0, lag_class=None, weight=0.0
    )


def is_neutral_link(effect: LinkEffect) -> bool:
    plain = effect.p_same is None and effect.lag_class is None
    return plain and effect.p_reach == 1.0 and effect.gain_mean == 1.0


def theme_effect(sector: SectorJudgement, baseline_sign: BaselineSign) -> ThemeEffect:
    weight = CONFIDENCE_WEIGHT[sector.confidence]
    target = SECTOR_DIRECTION[sector.call] * SECTOR_STRENGTH[sector.strength]
    return ThemeEffect(
        mean=baseline_sign * target * weight + (1.0 - weight),
        sigma=THEME_SIGMA[sector.confidence],
        weight=weight,
    )


def neutral_theme_effect() -> ThemeEffect:
    return ThemeEffect(mean=1.0, sigma=0.0, weight=0.0)


def mean_multiplier(effect: LinkEffect) -> float:
    sign = 1.0 if effect.p_same is None else 2.0 * effect.p_same - 1.0
    return effect.p_reach * effect.gain_mean * sign


def rank_score(p_exists: float, exposure_mean: float, alpha: float, effect: LinkEffect) -> float:
    return p_exists * math.pow(exposure_mean, alpha) * effect.p_reach * effect.gain_mean


def recentre(strengths: Sequence[Strength]) -> list[Strength]:
    if len(strengths) < RECENTRE_MIN_LINKS:
        return list(strengths)
    levels = [STRENGTH_ORDER.index(s) for s in strengths]
    shift = STRENGTH_ORDER.index(Strength.TYPICAL) - statistics.median_low(levels)
    top = len(STRENGTH_ORDER) - 1
    return [STRENGTH_ORDER[min(max(level + shift, 0), top)] for level in levels]


def reach_dist(effect: LinkEffect) -> Bernoulli:
    return Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=effect.p_reach))


def gain_dist(effect: LinkEffect) -> LogNormal:
    median = effect.gain_mean * math.exp(-0.5 * effect.gain_sigma**2)
    return LogNormal(
        kind=DistKind.LOGNORMAL, params=LogNormalParams(median=median, sigma=effect.gain_sigma)
    )


def sign_dist(effect: LinkEffect) -> Bernoulli | None:
    if effect.p_same is None:
        return None
    return Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=effect.p_same))


def theme_dist(effect: ThemeEffect) -> Normal:
    return Normal(kind=DistKind.NORMAL, params=NormalParams(mu=effect.mean, sigma=effect.sigma))


def pack_hash(pack: JudgePack) -> str:
    return content_hash(pack, frozenset())


def judgement_key(pack_digest: str, manifest: JudgeManifest) -> str:
    text = canonical_json(manifest) + ":" + pack_digest
    return JUDGEMENT_KEY_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()[:KEY_LENGTH]


def manifest_hash(manifest: FreezeManifest) -> str:
    return content_hash(manifest, frozenset())


def seal_hash(record: SealedJudgement) -> str:
    return content_hash(record, frozenset({"seal_hash"}))


def seal_judgement(
    pack: JudgePack,
    judgement_set: JudgementSet,
    day: date,
    manifest_digest: str,
    model_created_at: datetime | None,
    sealed_at: datetime,
    prev_hash: str,
) -> SealedJudgement:
    unsealed = SealedJudgement(
        hub_id=pack.hub_id,
        day=day,
        pack=pack,
        judgement_set=judgement_set,
        manifest_hash=manifest_digest,
        model_created_at=model_created_at,
        sealed_at=sealed_at,
        prev_hash=prev_hash,
        seal_hash="",
    )
    return unsealed.model_copy(update={"seal_hash": seal_hash(unsealed)})


def seal_is_valid(record: SealedJudgement, prev_hash: str) -> bool:
    judged = record.judgement_set
    return (
        record.prev_hash == prev_hash
        and record.seal_hash == seal_hash(record)
        and judged.pack_hash == pack_hash(record.pack)
        and judged.key == judgement_key(judged.pack_hash, judged.manifest)
    )


def seals_valid(records: Sequence[SealedJudgement]) -> bool:
    prev = SEAL_GENESIS
    for record in records:
        if not seal_is_valid(record, prev):
            return False
        prev = record.seal_hash
    return True
