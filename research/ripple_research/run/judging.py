import asyncio
import contextlib
from dataclasses import dataclass
from typing import cast

from ripple_contracts.enums import JudgementFlag, SlotKind
from ripple_contracts.judgement import (
    JudgementSet,
    is_neutral_link,
    judgement_key,
    pack_hash,
    recompute_effects,
)
from ripple_contracts.models import JUDGED_PIPELINE_VERSION, JudgementAdded, RunError, ScenarioSpec
from ripple_contracts.protocols import JudgementApplier, JudgementStore
from ripple_contracts.settings import Settings
from ripple_engine import JudgementMismatchError
from ripple_research.backends.budget import RunBudget
from ripple_research.errors import error_code
from ripple_research.judge.pack import JudgeInput, hypothetical_input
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
JUDGED_KINDS = frozenset({SlotKind.EDGE_REACH, SlotKind.EDGE_GAIN, SlotKind.THEME_GAIN})
FAILED_FLAGS = frozenset(
    {
        JudgementFlag.JUDGE_FAILED,
        JudgementFlag.JUDGE_TIMEOUT,
        JudgementFlag.JUDGE_BUDGET,
        JudgementFlag.NO_RECORDING,
    }
)


STORE_METHODS = ("save_judgement_set", "load_judgement_set", "judgement_set_for_spec")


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
    judge_input: JudgeInput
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


def _cached(context: RunContext, judge_input: JudgeInput) -> JudgementSet | None:
    if context.judging is None:
        return None
    digest = pack_hash(judge_input.pack)
    stored = context.judging.store.load_judgement_set(
        judgement_key(digest, judge_manifest(default_config()))
    )
    if stored is None or FAILED_FLAGS & set(stored.flags):
        return None
    return stored


def start_judge(context: RunContext) -> PendingJudgement | None:
    if context.judging is None or not context.settings.judge_enabled:
        return None
    judge_input = hypothetical_input(context.working_spec(), context.kb)
    stored = _cached(context, judge_input)
    if stored is not None:
        shown = recompute_effects(stored, judge_input.pack).model_copy(
            update={"flags": [*stored.flags, JudgementFlag.CACHED], "cost_usd": 0.0}
        )
        return PendingJudgement(judge_input, ready=JudgeOutcome(shown), stored=stored)
    manifest = judge_manifest(default_config())
    if context.judge_budget is None:
        message = "the spending limit leaves no room for the link judge on this question"
        context.log.emit(RunError(code=JUDGE_BUDGET_CODE, message=message, recoverable=True))
        flag = JudgementFlag.JUDGE_BUDGET
        return PendingJudgement(
            judge_input, ready=JudgeOutcome(unread_set(judge_input, manifest, flag, context.clock))
        )
    deadline = default_config().deadline_s * max(1.0, context.settings.replay_speed)
    task = asyncio.create_task(
        judge(judge_input, context.backend, context.clock, context.judge_budget, None, deadline)
    )
    return PendingJudgement(judge_input, task=task)


async def join_judge(context: RunContext, pending: PendingJudgement | None) -> None:
    if pending is None or context.judging is None:
        return
    shown = (await pending.outcome()).judgement_set
    context.log.emit(
        JudgementAdded(
            judgement_set_key=shown.key,
            links=shown.links,
            sector=shown.sector,
            flags=shown.flags,
        )
    )
    spec = context.working_spec()
    if has_effect(shown) and not is_judged(spec):
        try:
            applied = context.judging.applier.apply_judgements(spec, shown)
        except JudgementMismatchError as error:
            context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))
        else:
            if applied is not spec:
                adopt_spec(context, context.viewer.label(applied))
    saved = pending.stored if pending.stored is not None else shown
    context.judging.store.save_judgement_set(
        saved, pending.judge_input.pack, context.working_spec().input_hash
    )


def mark_from_parent(
    context: RunContext, pending: PendingJudgement | None, parent: ScenarioSpec
) -> PendingJudgement | None:
    if pending is None or pending.ready is None or pending.stored is None:
        return pending
    if context.judging is None:
        return pending
    found = context.judging.store.judgement_set_for_spec(parent.input_hash)
    if found is None or found.key != pending.stored.key:
        return pending
    shown = pending.ready.judgement_set
    flags = [*shown.flags, JudgementFlag.FROM_PARENT_RUN]
    pending.ready = JudgeOutcome(shown.model_copy(update={"flags": flags}))
    return pending
