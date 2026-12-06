import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from enum import StrEnum
from itertools import pairwise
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

type MapVersion = Literal["jmap-1"]
type SchemaVersion = Literal["judge-1"]
type PackRulesVersion = Literal["pack-1"]
type JudgeEffort = Literal["medium"]
type SignRule = Literal["same", "from_input"]
type BaselineSign = Literal[1, -1]
type SizeLabel = Literal[
    "disclosed, large", "disclosed, medium", "disclosed, small", "size not disclosed"
]

J_MAP_VERSION: MapVersion = "jmap-1"
SCHEMA_VERSION: SchemaVersion = "judge-1"
PACK_RULES_VERSION: PackRulesVersion = "pack-1"
J_MAP_SHA256 = "cc7329a4913f29778eaadd87021545b7698030913b88d22313a063b10ac263fc"
JUDGEMENT_KEY_PREFIX = "jdg_"
KEY_LENGTH = 16
SEAL_GENESIS = "0" * 64
RECENTRE_MIN_LINKS = 8
LARGE_SHARE = 0.25
MEDIUM_SHARE = 0.10
RATIONALE_MAX_CHARS = 240
LINK_NAMES = ("hub", "dst")
SECTOR_NAMES = ("hub",)
FORBIDDEN_SYMBOLS = frozenset("%$€¥£{}")
URL = re.compile(r"://|\bwww\.", re.IGNORECASE)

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

Probability = Annotated[float, Field(ge=0.0, le=1.0)]


def rationale_ok(text: str, placeholders: Sequence[str]) -> bool:
    bare = text
    for name in placeholders:
        bare = bare.replace("{" + name + "}", "")
    clean = not any(ch.isdigit() or ch in FORBIDDEN_SYMBOLS for ch in bare)
    fits = len(text) <= RATIONALE_MAX_CHARS and text.isprintable()
    return fits and clean and URL.search(bare) is None


def rationale_template(text: str, names: Mapping[str, Sequence[str]]) -> str:
    pairs = sorted(
        ((name, slot) for slot, found in names.items() for name in found if name),
        key=lambda pair: -len(pair[0]),
    )
    if not pairs:
        return text
    lookup = dict(pairs)
    pattern = re.compile("|".join(rf"(?<!\w){re.escape(name)}(?!\w)" for name, _ in pairs))
    return pattern.sub(lambda m: "{" + lookup[m.group(0)] + "}", text)


def render_rationale(template: str, names: Mapping[str, str]) -> str:
    for slot, name in names.items():
        template = template.replace("{" + slot + "}", name)
    return template


def size_label(basis: ExposureBasis, exposure_mean: float) -> SizeLabel:
    if basis is ExposureBasis.CLASS_PRIOR:
        return "size not disclosed"
    if exposure_mean >= LARGE_SHARE:
        return "disclosed, large"
    return "disclosed, medium" if exposure_mean >= MEDIUM_SHARE else "disclosed, small"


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
    sign_rule: SignRule
    exposure_basis: ExposureBasis
    size_label: SizeLabel
    dst_role: str
    dst_calendar: Calendar
    evidence: list[PackEvidence] = []


def _unique(ids: Sequence[str]) -> bool:
    return len(set(ids)) == len(ids)


class JudgePack(_Record):
    schema_version: SchemaVersion
    map_version: MapVersion
    mode: PackMode
    hub_id: str
    hub_name: str
    hub_direction: Literal["up", "down"] | None
    shock_class: KindId | None
    baseline_sign: BaselineSign
    passages: list[ShockPassage]
    edges: list[PackEdge]
    as_of: date

    @model_validator(mode="after")
    def _ordered_and_unique(self) -> "JudgePack":
        if not all(a.edge_id < b.edge_id for a, b in pairwise(self.edges)):
            raise ValueError("pack edges must be sorted by edge id and unique")
        if any(e.src_id != self.hub_id for e in self.edges):
            raise ValueError("pack edges must start at the hub")
        if not _unique([p.passage_id for p in self.passages]):
            raise ValueError("pack passage ids must be unique")
        if not all(_unique([v.evidence_id for v in e.evidence]) for e in self.edges):
            raise ValueError("evidence ids must be unique within a pack edge")
        return self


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
    p_same: Annotated[float, Field(gt=0.0, lt=1.0)] | None
    gain_mean: float = Field(ge=0.25, le=4.0)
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

    @model_validator(mode="after")
    def _checked_rationale(self) -> "JudgedLink":
        if not rationale_ok(self.judgement.rationale, LINK_NAMES):
            raise ValueError(f"unchecked rationale on {self.judgement.edge_id}")
        return self


class JudgedSector(_Record):
    judgement: SectorJudgement
    samples: list[SectorJudgement] = []
    flags: list[JudgementFlag] = []
    effect: ThemeEffect

    @model_validator(mode="after")
    def _checked_rationale(self) -> "JudgedSector":
        if not rationale_ok(self.judgement.rationale, SECTOR_NAMES):
            raise ValueError("unchecked sector rationale")
        return self


class JudgeManifest(_Record):
    model: str
    effort: JudgeEffort
    fallbacks: Literal[False] = False
    samples: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    max_tokens: int = Field(ge=1)
    prompt_sha256: str
    schema_version: SchemaVersion
    map_version: MapVersion
    pack_rules_version: PackRulesVersion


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
        if not _unique([link.judgement.edge_id for link in self.links]):
            raise ValueError("a judgement set judges each edge at most once")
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
    freeze: FreezeManifest
    model_created_at: AwareDatetime | None
    sealed_at: AwareDatetime
    prev_hash: str
    seal_hash: str

    @model_validator(mode="after")
    def _consistent(self) -> "SealedJudgement":
        problem = seal_problem(self)
        if problem is not None:
            raise ValueError(problem)
        return self


def versions_agree(pack: JudgePack, manifest: JudgeManifest) -> bool:
    return (
        pack.schema_version == manifest.schema_version
        and pack.map_version == manifest.map_version == J_MAP_VERSION
    )


def seal_problem(record: SealedJudgement) -> str | None:
    pack, judged = record.pack, record.judgement_set
    edge_ids = {e.edge_id for e in pack.edges}
    problems = (
        (pack.mode is not PackMode.HUB_DAY, "a sealed pack must be a hub-day pack"),
        (record.day != pack.as_of, "the sealed day must be the pack's as-of date"),
        (record.hub_id != pack.hub_id, "the sealed hub must be the pack's hub"),
        (judged.manifest != record.freeze.judge, "the set was not judged under the freeze"),
        (not versions_agree(pack, judged.manifest), "pack and manifest versions disagree"),
        (
            any(link.judgement.edge_id not in edge_ids for link in judged.links),
            "a judged edge is not in the pack",
        ),
    )
    return next((text for failed, text in problems if failed), None)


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


def neutral_link_effect() -> LinkEffect:
    return LinkEffect(
        p_reach=1.0, p_same=None, gain_mean=1.0, gain_sigma=0.0, lag_class=None, weight=0.0
    )


def is_neutral_link(effect: LinkEffect) -> bool:
    plain = effect.p_same is None and effect.lag_class is None
    return plain and effect.p_reach == 1.0 and effect.gain_mean == 1.0


def link_effect(judgement: LinkJudgement, sign_rule: SignRule, calendar: Calendar) -> LinkEffect:
    weight = CONFIDENCE_WEIGHT[judgement.confidence]
    reach = REACH_TARGET[judgement.reach]
    timing = judgement.timing
    effect = LinkEffect(
        p_reach=reach + (1.0 - weight) * (1.0 - reach),
        p_same=_p_same(judgement.direction, sign_rule, weight),
        gain_mean=math.pow(STRENGTH_TARGET[judgement.strength], weight),
        gain_sigma=GAIN_SIGMA[judgement.confidence],
        lag_class=None if timing is None else judged_lag(timing, calendar),
        weight=weight,
    )
    return neutral_link_effect() if is_neutral_link(effect) else effect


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


def neutral_theme_effect() -> ThemeEffect:
    return ThemeEffect(mean=1.0, sigma=0.0, weight=0.0)


def theme_effect(sector: SectorJudgement, baseline_sign: BaselineSign) -> ThemeEffect:
    weight = CONFIDENCE_WEIGHT[sector.confidence]
    target = SECTOR_DIRECTION[sector.call] * SECTOR_STRENGTH[sector.strength]
    mean = baseline_sign * target * weight + (1.0 - weight)
    if mean == 1.0:
        return neutral_theme_effect()
    return ThemeEffect(mean=mean, sigma=THEME_SIGMA[sector.confidence], weight=weight)


def recompute_effects(judgement_set: JudgementSet, pack: JudgePack) -> JudgementSet:
    if judgement_set.pack_hash != pack_hash(pack):
        raise ValueError("the pack is not the one this set was judged on")
    if not versions_agree(pack, judgement_set.manifest):
        raise ValueError("pack and manifest versions disagree")
    edges = {e.edge_id: e for e in pack.edges}
    links = []
    for link in judgement_set.links:
        edge = edges.get(link.judgement.edge_id)
        if edge is None:
            raise ValueError(f"judged edge {link.judgement.edge_id} is not in the pack")
        effect = link_effect(link.judgement, edge.sign_rule, edge.dst_calendar)
        links.append(link.model_copy(update={"effect": effect}))
    sector = judgement_set.sector
    if sector is not None:
        theme = theme_effect(sector.judgement, pack.baseline_sign)
        sector = sector.model_copy(update={"effect": theme})
    return judgement_set.model_copy(update={"links": links, "sector": sector})


def mean_multiplier(effect: LinkEffect, sign_prior: float) -> float:
    p = sign_prior if effect.p_same is None else effect.p_same
    return effect.p_reach * effect.gain_mean * (2.0 * p - 1.0)


def rank_score(p_exists: float, exposure_mean: float, alpha: float, effect: LinkEffect) -> float:
    return p_exists * math.pow(exposure_mean, alpha) * effect.p_reach * effect.gain_mean


def recentre(strengths: Sequence[Strength]) -> list[Strength]:
    n = len(strengths)
    if n < RECENTRE_MIN_LINKS:
        return list(strengths)
    levels = [STRENGTH_ORDER.index(s) for s in strengths]
    ordered = sorted(levels)
    low, high = ordered[(n - 1) // 2], ordered[n // 2]
    typical = STRENGTH_ORDER.index(Strength.TYPICAL)
    shift = typical - high if high < typical else typical - low if low > typical else 0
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
    freeze: FreezeManifest,
    model_created_at: datetime | None,
    sealed_at: datetime,
    prev_hash: str,
) -> SealedJudgement:
    unsealed = SealedJudgement(
        hub_id=pack.hub_id,
        day=pack.as_of,
        pack=pack,
        judgement_set=judgement_set,
        freeze=freeze,
        model_created_at=model_created_at,
        sealed_at=sealed_at,
        prev_hash=prev_hash,
        seal_hash="",
    )
    return unsealed.model_copy(update={"seal_hash": seal_hash(unsealed)})


def seal_matches_freeze(record: SealedJudgement, freeze: FreezeManifest) -> bool:
    return record.freeze == freeze and record.judgement_set.manifest == freeze.judge


def seal_is_valid(record: SealedJudgement, prev_hash: str) -> bool:
    judged = record.judgement_set
    return (
        seal_problem(record) is None
        and record.prev_hash == prev_hash
        and record.seal_hash == seal_hash(record)
        and judged.pack_hash == pack_hash(record.pack)
        and judged.key == judgement_key(judged.pack_hash, judged.manifest)
        and recompute_effects(judged, record.pack) == judged
    )


def seals_valid(records: Sequence[SealedJudgement]) -> bool:
    prev = SEAL_GENESIS
    seen: set[tuple[str, date]] = set()
    for record in records:
        day = (record.hub_id, record.day)
        if day in seen or not seal_is_valid(record, prev):
            return False
        seen.add(day)
        prev = record.seal_hash
    return True
