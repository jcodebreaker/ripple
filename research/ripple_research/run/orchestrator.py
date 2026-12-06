import asyncio
import contextlib
from collections.abc import AsyncIterator
from dataclasses import dataclass

from ripple_contracts.enums import ResearchMode, ShockClass, SlotStatus, Stage
from ripple_contracts.errors import RippleError
from ripple_contracts.models import (
    Budget,
    RunDone,
    RunError,
    RunEvent,
    RunRequest,
    RunStarted,
    ShockParsed,
    Slot,
)
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_research.agents.planner import gap_slot
from ripple_research.errors import error_code
from ripple_research.profile import ProfileServices, refresh_if_stale
from ripple_research.question.structurer import structure
from ripple_research.roles import MAX_ROUNDS, ROUND_DEADLINE_S, max_agents
from ripple_research.run.fork import finish_fork, fork_spec
from ripple_research.run.judging import (
    PendingJudgement,
    join_judge,
    parent_judgement,
    run_budgets,
    start_judge,
)
from ripple_research.run.ledger import ledger_entry
from ripple_research.run.mode import resolve_research_mode
from ripple_research.run.round import DEFAULT, RoundSteps, research_round
from ripple_research.run.setup import ResearchSetup, SetupConfig, live_setup, offline_setup
from ripple_research.run.simulate import RESEARCH_SKIPPED, Simulated, simulate
from ripple_research.run.specs import commit_spec, save_first_spec
from ripple_research.search.service import SearchService
from ripple_research.state.context import JudgeServices, RunContext
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog, slot_status
from ripple_research.viewer import Viewer

FATAL_CODE = "internal_error"
SETTLED = frozenset({SlotStatus.FILLED, SlotStatus.UNFILLED})


@dataclass(frozen=True)
class Services:
    kb: KnowledgeBase
    engine: Engine
    viewer: Viewer
    filings: FilingSource
    settings: Settings
    setup: SetupConfig
    profiles: ProfileServices | None = None
    judging: JudgeServices | None = None
    steps: RoundSteps = DEFAULT


def budget_summary(settings: Settings) -> Budget:
    return Budget(
        cost_cap_usd=settings.cost_cap_usd,
        max_agents=max_agents(),
        max_searches_per_agent=settings.max_searches_per_agent,
        round_deadline_s=ROUND_DEADLINE_S,
        max_rounds=MAX_ROUNDS,
    )


def _covered(current: Slot, covered: Slot | None) -> Slot:
    if covered is None:
        return current
    if current.status in SETTLED:
        return current.model_copy(update={"voi": covered.voi})
    return covered


def apply_coverage(context: RunContext) -> None:
    spec = context.working_spec()
    covered = {s.slot_id: s for s in context.engine.coverage(spec)}
    slots = [_covered(s, covered.get(s.slot_id)) for s in spec.slots]
    commit_spec(context, spec.model_copy(update={"slots": slots}))


async def refresh_target(context: RunContext, profiles: ProfileServices, entity_id: str) -> None:
    settings = context.settings
    report = await refresh_if_stale(
        profiles, entity_id, settings.profile_stale_days, settings.profile_refresh_deadline_s
    )
    if report is not None and report.accession is None and report.note:
        context.log.emit(RunError(code="profile_stale", message=report.note, recoverable=True))


def recoverable(context: RunContext, error: RippleError) -> None:
    context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))


async def first_round(
    context: RunContext, steps: RoundSteps
) -> tuple[bool, PendingJudgement | None]:
    try:
        ran = await research_round(context, 1, steps)
    except RippleError as error:
        recoverable(context, error)
        return False, start_judge(context, 1)
    return ran, start_judge(context, 1)


async def research(
    context: RunContext, v0: Simulated, steps: RoundSteps
) -> tuple[Simulated, PendingJudgement | None]:
    last = v0
    ran, pending = await first_round(context, steps)
    if not ran:
        return last, pending
    try:
        last = simulate(context, Stage.V1, 1, v0)
        apply_coverage(context)
        gaps = any(gap_slot(s) for s in context.working_spec().slots)
        if gaps and not context.budget.exhausted:
            await research_round(context, 2, steps)
    except RippleError as error:
        recoverable(context, error)
    except BaseException:
        if pending is not None:
            await pending.cancel()
        raise
    return last, pending


def finish(context: RunContext, previous: Simulated, flags: list[str]) -> None:
    version = previous.snapshot.version + 1
    simulated = simulate(context, Stage.FINAL, version, previous, flags)
    final = simulated.snapshot
    entry = context.kb.ledger_append(ledger_entry(context, simulated))
    unfilled = [s.slot_id for s in context.working_spec().slots if s.status == SlotStatus.UNFILLED]
    context.log.emit(
        RunDone(
            final_version=final.version,
            ledger_id=entry.ledger_id,
            cost_usd=context.measured_usd(),
            duration_s=context.clock.monotonic() - context.started,
            searches=context.searches,
            unfilled_slot_ids=unfilled,
        )
    )


class ResearchOrchestrator:
    def __init__(self, services: Services) -> None:
        self._services = services

    def _context(self, request: RunRequest) -> RunContext:
        services = self._services
        clock = services.setup.clock
        budget, judge_budget = run_budgets(services.settings, services.judging)
        return RunContext(
            request=request,
            settings=services.settings,
            kb=services.kb,
            engine=services.engine,
            viewer=services.viewer,
            filings=services.filings,
            clock=clock,
            log=EventLog(request.run_id, clock),
            mode=resolve_research_mode(services.settings, services.setup.credentials),
            backend=None,
            budget=budget,
            judge_budget=judge_budget,
            judging=services.judging,
            started=clock.monotonic(),
            opened_on=clock.now().date(),
        )

    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        context = self._context(request)
        task = asyncio.create_task(self._pipeline(context))
        try:
            async for event in context.log.drain():
                yield event
            await task
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async def _pipeline(self, context: RunContext) -> None:
        try:
            await self._steps(context)
        except RippleError as error:
            context.log.emit(
                RunError(code=error_code(error), message=str(error), recoverable=False)
            )
        except Exception as error:
            message = f"the run stopped on an internal error: {type(error).__name__}"
            context.log.emit(RunError(code=FATAL_CODE, message=message, recoverable=False))
            raise
        finally:
            await context.close_backend()
            context.log.close()

    def _attach(self, context: RunContext, setup: ResearchSetup) -> ResearchSetup:
        context.backend = setup.backend
        context.filings = setup.filings
        reader = context.search if setup.recorder is None else None
        context.documents = DocumentStore(setup.filings, context.kb, reader)
        return setup

    def _live(self, context: RunContext) -> ResearchSetup | None:
        if context.mode != ResearchMode.LIVE:
            return None
        setup = live_setup(self._services.setup, self._services.filings, context.run_id)
        if setup.backend is not None:
            context.search = SearchService(self._services.setup.search(), context.budget)
        return self._attach(context, setup)

    def _offline(self, context: RunContext) -> ResearchSetup:
        shock = context.working_spec().shock
        setup = offline_setup(self._services.setup, shock, self._services.filings)
        return self._attach(context, setup)

    def _record(self, context: RunContext, setup: ResearchSetup, merge: bool = False) -> None:
        directory = self._services.setup.record_dir
        if setup.recorder is None or directory is None:
            return
        if merge and not setup.recorder.calls:
            return
        shock = context.working_spec().shock
        try:
            setup.recorder.write(
                directory, ShockClass(shock.shock_class), shock.target_id, shock.question, merge
            )
        except OSError as error:
            message = f"could not write the recorded fixture: {error.strerror}"
            context.log.emit(RunError(code="record_failed", message=message, recoverable=True))

    async def _fork(self, context: RunContext, parent_run_id: str) -> None:
        latest = fork_spec(context, parent_run_id)
        pending = parent_judgement(context, latest)
        setup = None
        if pending is None and context.judging is not None and context.settings.judge_enabled:
            setup = self._live(context) or self._offline(context)
            pending = start_judge(context)
        await join_judge(context, pending)
        if setup is not None:
            self._record(context, setup, merge=True)
        finish_fork(context, parent_run_id, latest)

    async def _steps(self, context: RunContext) -> None:
        request = context.request
        context.log.emit(
            RunStarted(
                question=request.question,
                mode=context.mode,
                parent_run_id=request.parent_run_id,
                budget=budget_summary(context.settings),
            )
        )
        if request.parent_run_id is not None:
            await self._fork(context, request.parent_run_id)
            return
        live = self._live(context)
        shock, notes = await structure(context)
        context.log.emit(ShockParsed(shock=shock, notes=notes))
        if live is not None and self._services.profiles is not None:
            await refresh_target(context, self._services.profiles, shock.target_id)
        built = context.engine.build_spec(shock, context.kb, context.run_id)
        save_first_spec(context, context.viewer.label(built))
        v0 = simulate(context, Stage.V0, 0, None)
        apply_coverage(context)
        context.log.emit(slot_status(context.working_spec().slots))
        setup = live if live is not None else self._offline(context)
        if setup.backend is None:
            await join_judge(context, start_judge(context))
            finish(context, v0, [RESEARCH_SKIPPED])
            return
        last, pending = await research(context, v0, self._services.steps)
        await join_judge(context, pending)
        self._record(context, setup)
        apply_coverage(context)
        finish(context, last, [])
