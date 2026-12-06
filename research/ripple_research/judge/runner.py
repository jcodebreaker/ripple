import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from ripple_contracts.enums import AgentRole, AgentState, JudgementFlag
from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.judgement import (
    J_MAP_VERSION,
    PACK_RULES_VERSION,
    SCHEMA_VERSION,
    JudgedLink,
    JudgedSector,
    JudgeEffort,
    JudgeManifest,
    JudgementSet,
    PackEdge,
    judgement_key,
    pack_hash,
)
from ripple_research.backends.base import CallRequest, LLMBackend
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.clock import Clock
from ripple_research.errors import (
    AgentFailedError,
    AgentRefusedError,
    AgentTruncatedError,
    CallOverBudgetError,
    FixtureInvalidError,
    FixtureKeyMissingError,
)
from ripple_research.judge.aggregate import MIN_VALID_SAMPLES
from ripple_research.judge.checks import (
    Checked,
    batch_readings,
    check_link,
    check_sector,
    finish_links,
    unread_link,
)
from ripple_research.judge.pack import JudgeInput
from ripple_research.judge.schemas import JudgeBatchOutput
from ripple_research.prompts import load_prompt
from ripple_research.roles import (
    JUDGE_BATCH_SIZE,
    JUDGE_CALL_BUDGET_USD,
    JUDGE_EFFORT,
    JUDGE_SAMPLES,
    role_config,
)

JUDGE_KEY = "link_judge"
SECTOR_WANTED = "Also give the sector reading in this batch."
SECTOR_NOT_WANTED = "Give no sector reading in this batch (sector: null)."
REFUSED = "refused"
TRUNCATED = "truncated"
SCHEMA = "schema"
SERVED_MODEL = "served_model"
BUDGET = "budget"
NO_RECORDING = "no_recording"
FAILED = "failed"
BACKTICK_ESCAPE = "\\u0060"
FAILED_FLAGS = frozenset(
    {
        JudgementFlag.JUDGE_FAILED,
        JudgementFlag.JUDGE_TIMEOUT,
        JudgementFlag.JUDGE_BUDGET,
        JudgementFlag.NO_RECORDING,
    }
)


@dataclass(frozen=True)
class JudgeConfig:
    model: str
    effort: JudgeEffort
    samples: int
    batch_size: int
    max_tokens: int
    deadline_s: float


def default_config() -> JudgeConfig:
    role = role_config(AgentRole.LINK_JUDGE)
    return JudgeConfig(
        model=role.model,
        effort=JUDGE_EFFORT,
        samples=JUDGE_SAMPLES,
        batch_size=JUDGE_BATCH_SIZE,
        max_tokens=role.max_tokens,
        deadline_s=role.deadline_s,
    )


def prompt_sha256() -> str:
    text = load_prompt("link_judge") + "\n" + load_prompt("link_judge_user")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def judge_manifest(config: JudgeConfig) -> JudgeManifest:
    return JudgeManifest(
        model=config.model,
        effort=config.effort,
        samples=config.samples,
        batch_size=config.batch_size,
        max_tokens=config.max_tokens,
        prompt_sha256=prompt_sha256(),
        schema_version=SCHEMA_VERSION,
        map_version=J_MAP_VERSION,
        pack_rules_version=PACK_RULES_VERSION,
    )


@dataclass(frozen=True)
class Sample[T: BaseModel]:
    output: T | None
    served: str | None = None
    cost_usd: float = 0.0
    failure: str | None = None


@dataclass(frozen=True)
class BatchResult:
    edges: list[PackEdge]
    samples: list[Sample[JudgeBatchOutput]]
    timed_out: bool = False

    @property
    def valid(self) -> list[JudgeBatchOutput]:
        return [s.output for s in self.samples if s.output is not None]


@dataclass(frozen=True)
class JudgeOutcome:
    judgement_set: JudgementSet
    calls: int = 0
    failures: dict[str, int] = field(default_factory=dict)


def batches(edges: Sequence[PackEdge], size: int) -> list[list[PackEdge]]:
    ordered = sorted(edges, key=lambda e: e.edge_id)
    return [ordered[i : i + size] for i in range(0, len(ordered), size)] or [[]]


def render_user(judge_input: JudgeInput, edges: list[PackEdge], index: int, total: int) -> str:
    pack = judge_input.pack.model_copy(update={"edges": edges})
    body = json.dumps(pack.model_dump(mode="json"), indent=1, ensure_ascii=False)
    body = body.replace("`", BACKTICK_ESCAPE)
    sector = SECTOR_WANTED if index == 0 else SECTOR_NOT_WANTED
    return (
        load_prompt("link_judge_user")
        .replace("{batch}", str(index + 1))
        .replace("{batches}", str(total))
        .replace("{sector_line}", sector)
        .replace("{pack}", body)
    )


async def _quiet(state: AgentState, detail: str) -> None:
    return None


def _failure(error: Exception) -> str:
    if isinstance(error, FixtureKeyMissingError):
        return NO_RECORDING
    if isinstance(error, AgentRefusedError):
        return REFUSED
    if isinstance(error, AgentTruncatedError):
        return TRUNCATED
    if isinstance(error, CallOverBudgetError | BudgetExceeded):
        return BUDGET
    if isinstance(error, FixtureInvalidError):
        return SCHEMA
    if "does not fit" in str(error):
        return SCHEMA
    return FAILED


async def call_sample[T: BaseModel](
    backend: LLMBackend, request: CallRequest[T], model: str
) -> Sample[T]:
    try:
        result = await backend.call(request, _quiet)
    except (AgentFailedError, FixtureInvalidError, FixtureKeyMissingError, BudgetExceeded) as error:
        return Sample(None, failure=_failure(error))
    if result.served_model != model:
        return Sample(None, result.served_model, result.cost_usd, SERVED_MODEL)
    return Sample(result.output, result.served_model, result.cost_usd)


async def gather_samples[T: BaseModel](
    backend: LLMBackend, requests: Sequence[CallRequest[T]], model: str, deadline_s: float
) -> list[Sample[T]] | None:
    try:
        async with asyncio.timeout(deadline_s):
            return list(await asyncio.gather(*(call_sample(backend, r, model) for r in requests)))
    except TimeoutError:
        return None


def samples_flag[T: BaseModel](
    samples: Sequence[Sample[T]], timed_out: bool
) -> JudgementFlag | None:
    if timed_out:
        return JudgementFlag.JUDGE_TIMEOUT
    if sum(s.output is not None for s in samples) >= MIN_VALID_SAMPLES:
        return None
    if any(s.failure == BUDGET for s in samples):
        return JudgementFlag.JUDGE_BUDGET
    if samples and all(s.failure == NO_RECORDING for s in samples):
        return JudgementFlag.NO_RECORDING
    return JudgementFlag.JUDGE_FAILED


@dataclass(frozen=True)
class JudgeRun:
    backend: LLMBackend
    clock: Clock
    budget: RunBudget | None = None
    config: JudgeConfig = field(default_factory=default_config)
    deadline_s: float | None = None

    def request(
        self, judge_input: JudgeInput, edges: list[PackEdge], index: int, total: int, k: int
    ) -> CallRequest[JudgeBatchOutput]:
        config = self.config
        return CallRequest(
            key=f"{JUDGE_KEY}:{index}:{k}",
            role=AgentRole.LINK_JUDGE,
            model=config.model,
            effort=config.effort,
            system=load_prompt("link_judge"),
            user=render_user(judge_input, edges, index, total),
            output_type=JudgeBatchOutput,
            limits=AgentLimits(0, config.deadline_s, config.max_tokens, JUDGE_CALL_BUDGET_USD),
            max_tokens=config.max_tokens,
            run_budget=self.budget,
            fallbacks=False,
        )

    async def batch(
        self, judge_input: JudgeInput, edges: list[PackEdge], index: int, total: int
    ) -> BatchResult:
        requests = [
            self.request(judge_input, edges, index, total, k) for k in range(self.config.samples)
        ]
        deadline = self.deadline_s if self.deadline_s is not None else self.config.deadline_s
        samples = await gather_samples(self.backend, requests, self.config.model, deadline)
        if samples is None:
            return BatchResult(edges, [], timed_out=True)
        return BatchResult(edges, samples)


def _batch_flag(result: BatchResult) -> JudgementFlag | None:
    return samples_flag(result.samples, result.timed_out)


def _links(
    judge_input: JudgeInput, results: Sequence[BatchResult]
) -> tuple[list[JudgedLink], list[JudgementFlag]]:
    unread: dict[str, JudgedLink] = {}
    checked: list[Checked] = []
    flags: list[JudgementFlag] = []
    for result in results:
        ids = [e.edge_id for e in result.edges]
        readings = [batch_readings((r.judgement() for r in o.links), ids) for o in result.valid]
        failed = _batch_flag(result)
        if failed is not None and failed not in flags:
            flags.append(failed)
        for edge in result.edges:
            samples = [r[edge.edge_id] for r in readings if edge.edge_id in r]
            if failed is not None:
                unread[edge.edge_id] = unread_link(edge, samples, failed)
            elif len(samples) < MIN_VALID_SAMPLES:
                unread[edge.edge_id] = unread_link(edge, samples, JudgementFlag.JUDGE_MISSING)
            else:
                checked.append(check_link(edge, samples, judge_input))
    read = {link.judgement.edge_id: link for link in finish_links(checked)}
    merged = {**read, **unread}
    return [merged[e.edge_id] for e in judge_input.pack.edges if e.edge_id in merged], flags


def _sector(judge_input: JudgeInput, first: BatchResult) -> JudgedSector | None:
    if _batch_flag(first) is not None:
        return None
    samples = [o.sector.judgement() for o in first.valid if o.sector is not None]
    if len(samples) < MIN_VALID_SAMPLES:
        return None
    return check_sector(samples, judge_input)


def assemble(
    judge_input: JudgeInput,
    manifest: JudgeManifest,
    links: list[JudgedLink],
    sector: JudgedSector | None,
    flags: list[JudgementFlag],
    served: Sequence[str],
    clock: Clock,
    cost_usd: float,
) -> JudgementSet:
    digest = pack_hash(judge_input.pack)
    return JudgementSet(
        key=judgement_key(digest, manifest),
        pack_hash=digest,
        manifest=manifest,
        links=links,
        sector=sector,
        flags=flags,
        served_models=sorted(set(served)),
        created_at=clock.now(),
        cost_usd=max(0.0, cost_usd),
    )


def unread_set(
    judge_input: JudgeInput, manifest: JudgeManifest, flag: JudgementFlag, clock: Clock
) -> JudgementSet:
    links = [unread_link(e, [], flag) for e in judge_input.pack.edges]
    return assemble(judge_input, manifest, links, None, [flag], [], clock, 0.0)


async def judge(
    judge_input: JudgeInput,
    backend: LLMBackend | None,
    clock: Clock,
    budget: RunBudget | None = None,
    config: JudgeConfig | None = None,
    deadline_s: float | None = None,
) -> JudgeOutcome:
    config = config or default_config()
    manifest = judge_manifest(config)
    if not judge_input.informed:
        return JudgeOutcome(unread_set(judge_input, manifest, JudgementFlag.CAUSE_UNKNOWN, clock))
    if backend is None:
        return JudgeOutcome(unread_set(judge_input, manifest, JudgementFlag.NO_RECORDING, clock))
    run = JudgeRun(backend, clock, budget, config, deadline_s)
    spent = budget.measured_usd if budget is not None else 0.0
    groups = batches(judge_input.pack.edges, config.batch_size)
    results: list[BatchResult] = []
    for index, edges in enumerate(groups):
        results.append(await run.batch(judge_input, edges, index, len(groups)))
    samples = [s for r in results for s in r.samples]
    links, flags = _links(judge_input, results)
    sector = _sector(judge_input, results[0])
    served = [s.served for s in samples if s.output is not None and s.served is not None]
    cost = budget.measured_usd - spent if budget is not None else sum(s.cost_usd for s in samples)
    judged = assemble(judge_input, manifest, links, sector, flags, served, clock, cost)
    failures = Counter(s.failure for s in samples if s.failure is not None)
    calls = len(samples) + sum(config.samples for r in results if r.timed_out)
    return JudgeOutcome(judged, calls, dict(failures))
