import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ripple_contracts.enums import AgentRole, AgentState, JudgementFlag
from ripple_contracts.hashing import canonical_text
from ripple_contracts.judgement import JudgeEffort
from ripple_contracts.models import AgentStatus
from ripple_contracts.settings import Settings
from ripple_contracts.world import (
    CONFIDENCE_ORDER,
    W_MAP_SHA256,
    W_MAP_VERSION,
    Channel,
    ChannelDirection,
    ChannelJudgement,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    NewsCall,
    NewsReading,
    NewsVersionCall,
    WMapVersion,
    WorldModel,
    feature_mismatches,
    match_weight,
    neutral_judgement,
    news_lead,
    rationale_ok,
)
from ripple_engine import SHIPPED_WORLD_REGISTRY, WorldRegistry
from ripple_research.backends.base import CallRequest, LLMBackend
from ripple_research.backends.budget import AgentLimits, RunBudget, judge_reserve_active, micro_usd
from ripple_research.backends.pricing import call_ceiling_usd, reachable_models
from ripple_research.backends.request import (
    create_args,
    first_message,
    output_schema,
    prompt_chars,
)
from ripple_research.judge.aggregate import (
    MIN_VALID_SAMPLES,
    WIDE_STRENGTH_SPAN,
    agreed_ids,
    majority,
    ordinal_median,
)
from ripple_research.judge.runner import (
    BACKTICK_ESCAPE,
    FAILED_FLAGS,
    Sample,
    gather_samples,
    samples_flag,
)
from ripple_research.roles import JUDGE_EFFORT, JUDGE_SAMPLES, OPUS
from ripple_research.schemas import Output
from ripple_research.world.channels import (
    ROLE_ORDER,
    WORLD_ROLES,
    FactKind,
    ShareCategory,
    agent_role,
    guard_judgement,
    load_world_prompt,
)
from ripple_research.world.pack import (
    WORDED,
    ChannelJudgeInput,
    ChannelJudgePack,
    PackAnalogue,
    PackExposure,
    PackVersionId,
    world_pack_hash,
)
from ripple_research.world.sources import figures_allowed
from ripple_research.world.wording import wording_problem

type DefaultReach = Mapping[Channel, ChannelReach]
type ReadingKey = tuple[ChannelReach, ChannelDirection, ChannelStrength]
type Fits = Callable[[ChannelJudgePack], bool]

CHANNEL_JUDGE_KEY = "channel_judge"
CHECKS_VERSION = "world-judge-checks-1"
CHANNEL_JUDGE_MAX_TOKENS = 14_000
CHANNEL_JUDGE_DEADLINE_S = 180.0
CHANNEL_JUDGE_CALL_USD = 0.40
CHANNEL_JUDGE_RUN_USD = 1.20
MAX_PASSAGE_CHARS = 24_000
MAX_ANALOGUES = 12
MAX_EXPOSURES = 24
RATIONALE_HELP = (
    "One plain sentence, at most two hundred characters, with no digits, no number words, "
    "no percent or currency signs and no web addresses."
)
REPLACED_TEXT = "The cited sources bear on this channel; the model's own reason is not shown."
SKIPPED_DETAIL = "skipped: judging is switched off"
REACH_ORDER: tuple[ChannelReach, ...] = (
    ChannelReach.NO,
    ChannelReach.UNLIKELY,
    ChannelReach.POSSIBLE,
    ChannelReach.YES,
)
STRENGTH_ORDER: tuple[ChannelStrength, ...] = (
    ChannelStrength.MUCH_WEAKER,
    ChannelStrength.WEAKER,
    ChannelStrength.TYPICAL,
    ChannelStrength.STRONGER,
    ChannelStrength.MUCH_STRONGER,
)
SHARE_RANK: Mapping[ShareCategory, int] = {
    ShareCategory.LARGE: 0,
    ShareCategory.MEDIUM: 1,
    ShareCategory.SMALL: 2,
}
SIGN_CHANGING = frozenset({ChannelDirection.OPPOSITE, ChannelDirection.UNCLEAR})


class ChannelReading(Output):
    channel: Channel
    reach: ChannelReach
    direction: ChannelDirection
    strength: ChannelStrength
    timing: ChannelTiming | None
    confidence: Confidence
    rationale: str = Field(description=RATIONALE_HELP)
    evidence_ids: list[str]


class NewsAnswer(Output):
    call: NewsCall
    confidence: Confidence
    evidence_ids: list[str]


class VersionAnswer(Output):
    version_id: str
    channels: list[ChannelReading]
    news: NewsAnswer


class ChannelJudgeOutput(Output):
    versions: list[VersionAnswer]


class ChannelSample(WorldModel):
    reach: ChannelReach
    direction: ChannelDirection
    strength: ChannelStrength
    timing: ChannelTiming | None
    confidence: Confidence
    evidence_ids: list[str]


class JudgedChannel(WorldModel):
    judgement: ChannelJudgement
    samples: list[ChannelSample] = Field(default_factory=list)
    flags: list[JudgementFlag] = Field(default_factory=list)


class ChannelJudgeManifest(WorldModel):
    model: str
    effort: JudgeEffort
    samples: int = Field(ge=MIN_VALID_SAMPLES)
    max_tokens: int = Field(ge=1)
    prompt_sha256: str
    schema_sha256: str
    checks_version: str
    wmap_version: WMapVersion
    wmap_sha256: str
    registry_sha256: str


class ChannelJudgementSet(WorldModel):
    key: str
    pack_hash: str
    shown_pack_hash: str | None
    pack_version: PackVersionId
    manifest: ChannelJudgeManifest
    channels: list[JudgedChannel]
    news: NewsReading
    skipped: bool = False
    flags: list[JudgementFlag] = Field(default_factory=list)
    served_models: list[str] = Field(default_factory=list)
    cost_usd: float = Field(ge=0.0, allow_inf_nan=False)

    def judgements(self, version_id: str) -> list[ChannelJudgement]:
        return [c.judgement for c in self.channels if c.judgement.version_id == version_id]


@dataclass(frozen=True)
class ChannelJudgeConfig:
    model: str = OPUS
    effort: JudgeEffort = JUDGE_EFFORT
    samples: int = JUDGE_SAMPLES
    max_tokens: int = CHANNEL_JUDGE_MAX_TOKENS
    deadline_s: float = CHANNEL_JUDGE_DEADLINE_S
    call_budget_usd: float = CHANNEL_JUDGE_CALL_USD


@dataclass(frozen=True)
class ChannelJudgeOutcome:
    judgement_set: ChannelJudgementSet
    model_ids: dict[str, str]
    calls: int = 0
    failures: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class WorldBudgets:
    research: RunBudget
    judge: RunBudget | None
    judging: bool


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prompt_sha256() -> str:
    system = load_world_prompt("world_channel_judge")
    return _sha256(system + "\n" + load_world_prompt("world_channel_judge_user"))


def schema_sha256() -> str:
    return _sha256(canonical_text(output_schema(ChannelJudgeOutput)))


def channel_judge_manifest(
    config: ChannelJudgeConfig, registry: WorldRegistry = SHIPPED_WORLD_REGISTRY
) -> ChannelJudgeManifest:
    return ChannelJudgeManifest(
        model=config.model,
        effort=config.effort,
        samples=config.samples,
        max_tokens=config.max_tokens,
        prompt_sha256=prompt_sha256(),
        schema_sha256=schema_sha256(),
        checks_version=CHECKS_VERSION,
        wmap_version=W_MAP_VERSION,
        wmap_sha256=W_MAP_SHA256,
        registry_sha256=registry.sha256,
    )


def channel_judgement_key(pack_hash: str, manifest: ChannelJudgeManifest) -> str:
    return _sha256(
        canonical_text({"pack": pack_hash, "manifest": manifest.model_dump(mode="json")})
    )


def world_model_ids(config: ChannelJudgeConfig) -> dict[str, str]:
    ids = {agent_role(r).value: WORLD_ROLES[r].model for r in ROLE_ORDER}
    return dict(sorted({**ids, AgentRole.CHANNEL_JUDGE.value: config.model}.items()))


def world_budgets(settings: Settings) -> WorldBudgets:
    cap = settings.cost_cap_usd
    if not judge_reserve_active(settings, True):
        return WorldBudgets(RunBudget(cap), None, settings.judge_enabled)
    reserve = settings.judge_reserve_usd
    judge = RunBudget(min(reserve, CHANNEL_JUDGE_RUN_USD))
    return WorldBudgets(RunBudget(cap - reserve), judge, True)


def render_user(pack: ChannelJudgePack, default_reach: DefaultReach) -> str:
    body = json.dumps(pack.model_dump(mode="json"), indent=1, ensure_ascii=False)
    defaults = ", ".join(f"{c.value} {default_reach[c].value}" for c in sorted(default_reach))
    return (
        load_world_prompt("world_channel_judge_user")
        .replace("{versions}", ", ".join(v.version_id for v in pack.versions))
        .replace("{defaults}", defaults)
        .replace("{pack}", body.replace("`", BACKTICK_ESCAPE))
    )


def judge_request(
    pack: ChannelJudgePack,
    default_reach: DefaultReach,
    config: ChannelJudgeConfig,
    budget: RunBudget | None,
    sample: int,
) -> CallRequest[ChannelJudgeOutput]:
    return CallRequest(
        key=f"{CHANNEL_JUDGE_KEY}:0:{sample}",
        role=AgentRole.CHANNEL_JUDGE,
        model=config.model,
        effort=config.effort,
        system=load_world_prompt("world_channel_judge"),
        user=render_user(pack, default_reach),
        output_type=ChannelJudgeOutput,
        limits=AgentLimits(0, config.deadline_s, config.max_tokens, config.call_budget_usd),
        max_tokens=config.max_tokens,
        run_budget=budget,
        fallbacks=False,
    )


def request_ceiling_usd[T: BaseModel](request: CallRequest[T]) -> float:
    args = create_args(request, False)
    chars = prompt_chars(args, first_message(request.user))
    models = reachable_models(args.model, args.fallbacks)
    return call_ceiling_usd(chars, request.max_tokens, 0, models)


def _rebuilt(pack: ChannelJudgePack, **update: object) -> ChannelJudgePack:
    return ChannelJudgePack.model_validate({**pack.model_dump(), **update})


def _analogue_weight(pack: ChannelJudgePack, analogue: PackAnalogue, gamma: float) -> float:
    return max(
        match_weight(
            feature_mismatches(pack.event_type, v.features, analogue.event_type, analogue.features),
            gamma,
        )
        for v in pack.versions
    )


def _exposure_rank(exposure: PackExposure) -> tuple[bool, int, str, str, str]:
    share = 3 if exposure.share is None else SHARE_RANK[exposure.share]
    regional = exposure.kind is FactKind.REGIONAL_REVENUE
    return regional, share, exposure.target_id, exposure.kind.value, exposure.region or ""


def _exposure_key(exposure: PackExposure) -> tuple[str, str, str]:
    return exposure.target_id, exposure.kind.value, exposure.region or ""


def protected_passages(pack: ChannelJudgePack) -> set[str]:
    return {c.evidence_ids[0] for c in pack.channels if c.evidence_ids}


def passage_order(pack: ChannelJudgePack) -> list[str]:
    protected = protected_passages(pack)
    cited = {i for c in pack.channels for i in c.evidence_ids}
    now = {p.evidence_id for p in pack.passages if p.now}
    exposed = {i for e in pack.exposures for i in e.evidence_ids}

    def rank(evidence_id: str) -> tuple[int, str]:
        levels = (protected, cited, now, exposed)
        level = next((n for n, ids in enumerate(levels) if evidence_id in ids), len(levels))
        return level, evidence_id

    return sorted((p.evidence_id for p in pack.passages), key=rank)


def keep_passages(pack: ChannelJudgePack, keep: set[str]) -> ChannelJudgePack:
    channels = []
    for item in pack.channels:
        ids = [i for i in item.evidence_ids if i in keep]
        uncited = {"applies": "unclear", "direction": "unclear", "whys": [], "cited": False}
        update: dict[str, object] = (
            {"evidence_ids": ids} if ids else {"evidence_ids": [], **uncited}
        )
        channels.append(item.model_copy(update=update))
    exposures = []
    for exposure in pack.exposures:
        ids = [i for i in exposure.evidence_ids if i in keep]
        if ids or exposure.kind is FactKind.REGIONAL_REVENUE:
            exposures.append(exposure.model_copy(update={"evidence_ids": ids}))
    noted = [
        n.model_copy(update={"evidence_ids": [i for i in n.evidence_ids if i in keep]})
        for n in pack.noted
        if set(n.evidence_ids) & keep
    ]
    return _rebuilt(
        pack,
        passages=[p for p in pack.passages if p.evidence_id in keep],
        channels=channels,
        exposures=exposures,
        noted=noted,
    )


def capped_pack(pack: ChannelJudgePack, gamma: float) -> ChannelJudgePack:
    analogues = sorted(
        pack.analogues, key=lambda a: (-_analogue_weight(pack, a, gamma), a.event_id)
    )
    exposures = sorted(pack.exposures, key=_exposure_rank)[:MAX_EXPOSURES]
    sizes = {p.evidence_id: len(p.text) for p in pack.passages}
    protected = protected_passages(pack)
    keep: set[str] = set()
    total = 0
    for evidence_id in passage_order(pack):
        size = sizes[evidence_id]
        if evidence_id in protected or total + size <= MAX_PASSAGE_CHARS:
            keep.add(evidence_id)
            total += size
    capped = _rebuilt(
        pack,
        analogues=sorted(analogues[:MAX_ANALOGUES], key=lambda a: a.event_id),
        exposures=sorted(exposures, key=_exposure_key),
    )
    return keep_passages(capped, keep)


def trim_once(pack: ChannelJudgePack) -> ChannelJudgePack | None:
    if pack.noted:
        return _rebuilt(pack, noted=pack.noted[:-1])
    if pack.exposures:
        worst = max(pack.exposures, key=_exposure_rank)
        return _rebuilt(pack, exposures=[e for e in pack.exposures if e is not worst])
    protected = protected_passages(pack)
    removable = [i for i in passage_order(pack) if i not in protected]
    if not removable:
        return None
    return keep_passages(pack, {p.evidence_id for p in pack.passages} - {removable[-1]})


def fit_pack(pack: ChannelJudgePack, fits: Fits) -> ChannelJudgePack | None:
    current: ChannelJudgePack | None = pack
    while current is not None and not fits(current):
        current = trim_once(current)
    return current


def judge_limit_usd(budget: RunBudget) -> float:
    return min(budget.cap_usd - budget.spent_usd, CHANNEL_JUDGE_RUN_USD)


def shown_pack(
    pack: ChannelJudgePack,
    default_reach: DefaultReach,
    config: ChannelJudgeConfig,
    limit_usd: float,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
) -> ChannelJudgePack | None:
    def fits(candidate: ChannelJudgePack) -> bool:
        ceiling = request_ceiling_usd(judge_request(candidate, default_reach, config, None, 0))
        return config.samples * micro_usd(ceiling) <= micro_usd(limit_usd)

    return fit_pack(capped_pack(pack, registry.record_rule.gamma), fits)


def _lower(confidence: Confidence) -> Confidence:
    return CONFIDENCE_ORDER[max(0, CONFIDENCE_ORDER.index(confidence) - 1)]


def _confident(confidence: Confidence) -> bool:
    return CONFIDENCE_ORDER.index(confidence) >= CONFIDENCE_ORDER.index(Confidence.MEDIUM)


def rationale_fit(text: str) -> bool:
    plain = rationale_ok(text) and wording_problem(text) is None
    return plain and WORDED.search(text) is None


def _sample(reading: ChannelReading, shown: set[str]) -> tuple[ChannelSample, bool]:
    kept = [i for i in reading.evidence_ids if i in shown]
    sample = ChannelSample(
        reach=reading.reach,
        direction=reading.direction,
        strength=reading.strength,
        timing=reading.timing,
        confidence=reading.confidence,
        evidence_ids=sorted(set(kept)),
    )
    return sample, kept != reading.evidence_ids


def _ordered(samples: Sequence[ChannelSample]) -> list[ChannelSample]:
    return sorted(samples, key=lambda s: s.model_dump_json())


def _is_neutral(judgement: ChannelJudgement, reach: ChannelReach) -> bool:
    n = neutral_judgement(judgement.version_id, judgement.channel, reach)
    found = (
        judgement.reach,
        judgement.direction,
        judgement.strength,
        judgement.timing,
        judgement.confidence,
    )
    return found == (n.reach, n.direction, n.strength, n.timing, n.confidence)


def _rationale(readings: Sequence[ChannelReading], key: ReadingKey) -> str | None:
    texts = sorted(
        r.rationale.strip() for r in readings if (r.reach, r.direction, r.strength) == key
    )
    return next((t for t in texts if rationale_fit(t)), None)


def check_channel(
    pack: ChannelJudgePack,
    version_id: str,
    channel: Channel,
    readings: Sequence[ChannelReading],
    reach: ChannelReach,
) -> JudgedChannel:
    tiers = {p.evidence_id: p.tier for p in pack.passages}
    cleaned = [_sample(r, set(tiers)) for r in readings]
    samples = [s for s, _ in cleaned]
    flags: list[JudgementFlag] = []
    if any(changed for _, changed in cleaned):
        flags.append(JudgementFlag.BAD_CITATION)
    levels = [STRENGTH_ORDER.index(s.strength) for s in samples]
    disagree = len({s.direction for s in samples}) > 1
    disagree = disagree or max(levels) - min(levels) >= WIDE_STRENGTH_SPAN
    confidence = ordinal_median([s.confidence for s in samples], CONFIDENCE_ORDER)
    if disagree:
        flags.append(JudgementFlag.SAMPLES_DISAGREE)
        confidence = _lower(confidence)
    direction = majority([s.direction for s in samples]) or ChannelDirection.SAME_AS_HISTORY
    voters = (
        [s for s in samples if s.direction is direction] if direction in SIGN_CHANGING else samples
    )
    strength = ordinal_median([s.strength for s in samples], STRENGTH_ORDER)
    picked = ordinal_median([s.reach for s in samples], REACH_ORDER)
    judgement = ChannelJudgement(
        version_id=version_id,
        channel=channel,
        reach=picked,
        direction=direction,
        strength=strength,
        timing=majority([s.timing for s in samples]),
        confidence=confidence,
        rationale=REPLACED_TEXT,
        evidence_ids=agreed_ids([s.evidence_ids for s in voters]),
    )
    if direction in SIGN_CHANGING and not (judgement.evidence_ids and _confident(confidence)):
        flags.append(JudgementFlag.FLIP_UNGROUNDED)
        judgement = neutral_judgement(version_id, channel, reach)
    else:
        rationale = _rationale(readings, (picked, direction, strength))
        if rationale is None:
            flags.append(JudgementFlag.RATIONALE_REPLACED)
        else:
            judgement = judgement.model_copy(update={"rationale": rationale})
    own = pack.channel(channel).evidence_ids
    cited = [i for i in own if figures_allowed(tiers[i])]
    guarded = guard_judgement(judgement, cited, reach)
    if not set(judgement.evidence_ids) & set(cited):
        if not _is_neutral(judgement, reach):
            flags.append(JudgementFlag.UNGROUNDED)
    elif guarded.evidence_ids != judgement.evidence_ids:
        flags.append(JudgementFlag.BAD_CITATION)
    return JudgedChannel(judgement=guarded, samples=_ordered(samples), flags=sorted(set(flags)))


def unread_channel(
    version_id: str,
    channel: Channel,
    reach: ChannelReach,
    samples: Sequence[ChannelSample],
    flag: JudgementFlag | None,
) -> JudgedChannel:
    return JudgedChannel(
        judgement=neutral_judgement(version_id, channel, reach),
        samples=_ordered(samples),
        flags=[] if flag is None else [flag],
    )


def no_signal(version_id: str) -> NewsVersionCall:
    return NewsVersionCall(
        version_id=version_id, call=NewsCall.NO_SIGNAL, confidence=Confidence.LOW
    )


def check_news(
    pack: ChannelJudgePack, version_id: str, answers: Sequence[NewsAnswer]
) -> NewsVersionCall:
    if len(answers) < MIN_VALID_SAMPLES:
        return no_signal(version_id)
    call = majority([a.call for a in answers])
    if call is None or call is NewsCall.NO_SIGNAL:
        return no_signal(version_id)
    now = {p.evidence_id for p in pack.passages if p.now}
    voters = [a for a in answers if a.call is call]
    ids = agreed_ids([[i for i in a.evidence_ids if i in now] for a in voters])
    if not ids:
        return no_signal(version_id)
    confidence = ordinal_median([a.confidence for a in answers], CONFIDENCE_ORDER)
    return NewsVersionCall(
        version_id=version_id, call=call, confidence=confidence, evidence_ids=ids
    )


def news_reading(calls: Sequence[NewsVersionCall]) -> NewsReading:
    ordered = sorted(calls, key=lambda c: c.version_id)
    return NewsReading(version_id=news_lead(ordered), per_version=ordered)


type Readings = dict[tuple[str, Channel], list[ChannelReading]]


def _readings(
    outputs: Sequence[ChannelJudgeOutput],
) -> tuple[Readings, dict[str, list[NewsAnswer]]]:
    readings: Readings = {}
    news: dict[str, list[NewsAnswer]] = {}
    for output in outputs:
        seen: set[tuple[str, Channel]] = set()
        heard: set[str] = set()
        for answer in output.versions:
            if answer.version_id not in heard:
                heard.add(answer.version_id)
                news.setdefault(answer.version_id, []).append(answer.news)
            for reading in answer.channels:
                slot = (answer.version_id, reading.channel)
                if slot not in seen:
                    seen.add(slot)
                    readings.setdefault(slot, []).append(reading)
    return readings, news


def judged_channels(
    pack: ChannelJudgePack,
    outputs: Sequence[ChannelJudgeOutput],
    default_reach: DefaultReach,
    failed: JudgementFlag | None,
    read: bool = True,
) -> tuple[list[JudgedChannel], NewsReading]:
    readings, news = _readings(outputs)
    shown = {p.evidence_id for p in pack.passages}
    channels: list[JudgedChannel] = []
    calls: list[NewsVersionCall] = []
    for version in pack.versions:
        vid = version.version_id
        unread = failed is not None or not read
        calls.append(no_signal(vid) if unread else check_news(pack, vid, news.get(vid, [])))
        for item in pack.channels:
            found = readings.get((vid, item.channel), [])
            reach = default_reach[item.channel]
            samples = [_sample(r, shown)[0] for r in found]
            if unread:
                channels.append(unread_channel(vid, item.channel, reach, samples, failed))
            elif len(found) < MIN_VALID_SAMPLES:
                flag = JudgementFlag.JUDGE_MISSING
                channels.append(unread_channel(vid, item.channel, reach, samples, flag))
            else:
                channels.append(check_channel(pack, vid, item.channel, found, reach))
    return channels, news_reading(calls)


def assemble(
    judge_input: ChannelJudgeInput,
    manifest: ChannelJudgeManifest,
    shown: ChannelJudgePack | None,
    judged: tuple[list[JudgedChannel], NewsReading],
    flags: list[JudgementFlag],
    served: Sequence[str],
    cost_usd: float,
    skipped: bool = False,
) -> ChannelJudgementSet:
    channels, news = judged
    return ChannelJudgementSet(
        key=channel_judgement_key(judge_input.pack_hash, manifest),
        pack_hash=judge_input.pack_hash,
        shown_pack_hash=None if shown is None else world_pack_hash(shown),
        pack_version=judge_input.pack.pack_version,
        manifest=manifest,
        channels=channels,
        news=news,
        skipped=skipped,
        flags=flags,
        served_models=sorted(set(served)),
        cost_usd=max(0.0, round(cost_usd, 6)),
    )


def unread_set(
    judge_input: ChannelJudgeInput,
    manifest: ChannelJudgeManifest,
    default_reach: DefaultReach,
    flag: JudgementFlag | None,
) -> ChannelJudgementSet:
    judged = judged_channels(judge_input.pack, [], default_reach, flag, read=False)
    flags = [] if flag is None else [flag]
    return assemble(judge_input, manifest, None, judged, flags, [], 0.0, skipped=flag is None)


async def judge_channels(
    judge_input: ChannelJudgeInput,
    backend: LLMBackend | None,
    budget: RunBudget | None,
    *,
    enabled: bool = True,
    config: ChannelJudgeConfig | None = None,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
    deadline_s: float | None = None,
) -> ChannelJudgeOutcome:
    config = config or ChannelJudgeConfig()
    manifest = channel_judge_manifest(config, registry)
    models = world_model_ids(config)
    reach = registry.default_reach(judge_input.pack.event_type)

    def unread(flag: JudgementFlag | None) -> ChannelJudgeOutcome:
        return ChannelJudgeOutcome(unread_set(judge_input, manifest, reach, flag), models)

    if not enabled:
        return unread(None)
    if budget is None:
        return unread(JudgementFlag.JUDGE_BUDGET)
    if backend is None:
        return unread(JudgementFlag.NO_RECORDING)
    shown = shown_pack(judge_input.pack, reach, config, judge_limit_usd(budget), registry)
    if shown is None:
        return unread(JudgementFlag.JUDGE_BUDGET)
    spent = budget.measured_usd
    requests = [judge_request(shown, reach, config, budget, k) for k in range(config.samples)]
    deadline = deadline_s if deadline_s is not None else config.deadline_s
    gathered = await gather_samples(backend, requests, config.model, deadline)
    samples: list[Sample[ChannelJudgeOutput]] = gathered or []
    failed = samples_flag(samples, gathered is None)
    outputs = [s.output for s in samples if s.output is not None]
    judged = judged_channels(shown, outputs, reach, failed)
    served = [s.served for s in samples if s.output is not None and s.served is not None]
    flags = [] if failed is None else [failed]
    cost = budget.measured_usd - spent
    judgement_set = assemble(judge_input, manifest, shown, judged, flags, served, cost)
    failures = Counter(s.failure for s in samples if s.failure is not None)
    calls = config.samples if gathered is None else len(samples)
    return ChannelJudgeOutcome(judgement_set, models, calls, dict(sorted(failures.items())))


def channel_judge_status(judgement_set: ChannelJudgementSet, round_no: int = 0) -> AgentStatus:
    failed = sorted(FAILED_FLAGS & set(judgement_set.flags))
    detail = f"stopped: {', '.join(failed)}" if failed else "judged the channels"
    if judgement_set.skipped:
        detail = SKIPPED_DETAIL
    stopped = bool(failed) or judgement_set.skipped
    return AgentStatus(
        agent_id=CHANNEL_JUDGE_KEY,
        role=AgentRole.CHANNEL_JUDGE,
        state=AgentState.STOPPED if stopped else AgentState.DONE,
        round=round_no,
        detail=detail,
        cost_usd=judgement_set.cost_usd,
    )
