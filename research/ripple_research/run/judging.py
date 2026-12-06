import asyncio
import contextlib
from dataclasses import dataclass
from typing import cast

from ripple_contracts.enums import AgentRole, AgentState, JudgementFlag, SlotKind
from ripple_contracts.judgement import (
    JudgementSet,
    JudgePack,
    is_neutral_link,
    judgement_key,
    pack_hash,
    recompute_effects,
)
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
    AgentStatus,
    JudgementAdded,
    RunError,
    ScenarioSpec,
)
from ripple_contracts.protocols import JudgementApplier, JudgementStore
from ripple_contracts.settings import Settings
from ripple_engine import JudgementMismatchError
from ripple_research.backends.budget import RunBudget
from ripple_research.errors import error_code
from ripple_research.judge.pack import hypothetical_input
from ripple_research.judge.runner import (
    JudgeOutcome,
    default_config,
    judge,
    judge_manifest,
    unread_set,
)
from ripple_research.run.specs import adopt_spec
from ripple_research.state.context import JudgeServices, RunContext

JUDGE_BUDGET_CODE = "judge_budget"
JUDGE_AGENT_ID = "link_judge"
JUDGED_KINDS = frozenset({SlotKind.EDGE_REACH, SlotKind.EDGE_GAIN, SlotKind.THEME_GAIN})
FAILED_FLAGS = frozenset(
    {
        JudgementFlag.JUDGE_FAILED,
        JudgementFlag.JUDGE_TIMEOUT,
        JudgementFlag.JUDGE_BUDGET,
        JudgementFlag.NO_RECORDING,
    }
)


STORE_METHODS = (
    "save_judgement_set",
    "load_judgement_set",
    "judgement_set_for_spec",
    "judgement_pack",
)


def as_applier(value: object) -> JudgementApplier | None:
    if callable(getattr(value, "apply_judgements", None)):
        return cast(JudgementApplier, value)
    return None


def as_store(value: object) -> JudgementStore | None:
    if all(callable(getattr(value, n, None)) for n in STORE_METHODS):
        return cast(JudgementStore, value)
    return None


def judge_services(
    engine: object,
    kb: object,
    applier: JudgementApplier | None = None,
    store: JudgementStore | None = None,
) -> JudgeServices | None:
    found_applier = applier if applier is not None else as_applier(engine)
    found_store = store if store is not None else as_store(kb)
    if found_applier is None or found_store is None:
        return None
    return JudgeServices(found_applier, found_store)


def judge_reserved(settings: Settings, judging: JudgeServices | None) -> bool:
    reserve = settings.judge_reserve_usd
    active = judging is not None and settings.judge_enabled
    return active and 0.0 < reserve < settings.cost_cap_usd


def run_budgets(
    settings: Settings, judging: JudgeServices | None
) -> tuple[RunBudget, RunBudget | None]:
    cap = settings.cost_cap_usd
    if not judge_reserved(settings, judging):
        return RunBudget(cap), None
    reserve = settings.judge_reserve_usd
    return RunBudget(cap - reserve), RunBudget(reserve)


def is_judged(spec: ScenarioSpec) -> bool:
    kinds = any(s.kind in JUDGED_KINDS for s in spec.slots)
    return kinds or spec.pipeline_version == JUDGED_PIPELINE_VERSION


def has_effect(judgement_set: JudgementSet) -> bool:
    links = any(not is_neutral_link(link.effect) for link in judgement_set.links)
    sector = judgement_set.sector
    return links or (sector is not None and sector.effect.mean != 1.0)


@dataclass
class PendingJudgement:
    pack: JudgePack
    round: int = 0
    task: asyncio.Task[JudgeOutcome] | None = None
    ready: JudgeOutcome | None = None
    stored: JudgementSet | None = None

    async def outcome(self) -> JudgeOutcome:
        if self.ready is not None:
            return self.ready
        if self.task is None:
            raise RuntimeError("the link judge was never started")
        return await self.task

    async def cancel(self) -> None:
        if self.task is not None and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task


def _usable(found: JudgementSet | None) -> JudgementSet | None:
    if found is None or FAILED_FLAGS & set(found.flags):
        return None
    return found


def _reused(
    stored: JudgementSet, pack: JudgePack, extra: list[JudgementFlag], round_no: int
) -> PendingJudgement:
    flags = [*stored.flags, JudgementFlag.CACHED, *extra]
    shown = recompute_effects(stored, pack).model_copy(update={"flags": flags, "cost_usd": 0.0})
    return PendingJudgement(pack, round_no, ready=JudgeOutcome(shown), stored=stored)


def start_judge(context: RunContext, round_no: int = 0) -> PendingJudgement | None:
    if context.judging is None or not context.settings.judge_enabled:
        return None
    judge_input = hypothetical_input(context.working_spec(), context.kb, context.run_day())
    manifest = judge_manifest(default_config())
    key = judgement_key(pack_hash(judge_input.pack), manifest)
    stored = _usable(context.judging.store.load_judgement_set(key))
    if stored is not None:
        return _reused(stored, judge_input.pack, [], round_no)
    if context.judge_budget is None:
        message = "the spending limit leaves no room for the link judge on this question"
        context.log.emit(RunError(code=JUDGE_BUDGET_CODE, message=message, recoverable=True))
        unread = unread_set(judge_input, manifest, JudgementFlag.JUDGE_BUDGET, context.clock)
        return PendingJudgement(judge_input.pack, round_no, ready=JudgeOutcome(unread))
    deadline = default_config().deadline_s * max(1.0, context.settings.replay_speed)
    task = asyncio.create_task(
        judge(judge_input, context.backend, context.clock, context.judge_budget, None, deadline)
    )
    return PendingJudgement(judge_input.pack, round_no, task=task)


def parent_judgement(context: RunContext, parent: ScenarioSpec) -> PendingJudgement | None:
    if context.judging is None or not context.settings.judge_enabled:
        return None
    if context.working_spec().shock.shock_id != parent.shock.shock_id:
        return None
    store = context.judging.store
    stored = _usable(store.judgement_set_for_spec(parent.input_hash))
    pack = None if stored is None else store.judgement_pack(stored.key)
    if stored is None or pack is None:
        return None
    return _reused(stored, pack, [JudgementFlag.FROM_PARENT_RUN], 0)


def _status(pending: PendingJudgement, shown: JudgementSet) -> AgentStatus:
    failed = sorted(FAILED_FLAGS & set(shown.flags))
    reused = JudgementFlag.CACHED in shown.flags
    detail = "reused a stored judgement" if reused else "judged the links"
    if failed:
        detail = f"stopped: {', '.join(failed)}"
    return AgentStatus(
        agent_id=JUDGE_AGENT_ID,
        role=AgentRole.LINK_JUDGE,
        state=AgentState.STOPPED if failed else AgentState.DONE,
        round=pending.round,
        detail=detail,
        cost_usd=shown.cost_usd,
    )


def _apply(context: RunContext, judging: JudgeServices, shown: JudgementSet) -> bool:
    spec = context.working_spec()
    if is_judged(spec):
        return False
    try:
        applied = judging.applier.apply_judgements(spec, shown)
    except JudgementMismatchError as error:
        context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))
        return False
    if applied is not spec:
        adopt_spec(context, context.viewer.label(applied))
    return True


async def join_judge(context: RunContext, pending: PendingJudgement | None) -> None:
    if pending is None or context.judging is None:
        return
    shown = (await pending.outcome()).judgement_set
    context.log.emit(_status(pending, shown))
    flags = list(shown.flags)
    if has_effect(shown) and not _apply(context, context.judging, shown):
        flags.append(JudgementFlag.NOT_APPLIED)
    context.log.emit(
        JudgementAdded(
            judgement_set_key=shown.key, links=shown.links, sector=shown.sector, flags=flags
        )
    )
    saved = pending.stored if pending.stored is not None else shown
    context.judging.store.save_judgement_set(saved, pending.pack, context.working_spec().input_hash)
