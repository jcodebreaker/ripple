import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from ripple_app.runs.clock import Clock, utc_now
from ripple_contracts.enums import JudgementFlag, ResearchMode, Stage
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.models import (
    Budget,
    EdgeUpdated,
    EventPayload,
    JudgementAdded,
    RunDone,
    RunError,
    RunEvent,
    RunRequest,
    RunStarted,
    ScenarioSpec,
    ShockParsed,
    SimDiff,
    SimSnapshot,
    Snapshot,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_testing.app.fixture_agents import gap_round, research_round
from ripple_testing.app.fixture_engine import FixtureEngine
from ripple_testing.app.fixture_ledger import ledger_entry
from ripple_testing.app.fixture_shock import apply_overrides, parse_question
from ripple_testing.app.fixture_spec import restamp, with_assumptions
from ripple_testing.app.fixture_steps import Round, slot_status
from ripple_testing.fake_judgement import fake_judgement_set

type Sleep = Callable[[float], Awaitable[None]]
type Pair = tuple[ScenarioSpec, Snapshot]

UNSUPPORTED = RunError(
    code="unsupported_question",
    message=(
        "Ripple can answer what-ifs about a company's leader leaving or a big buyer cutting"
        " its spending, for the companies it covers. Try “What if Nvidia's CEO left?”"
    ),
    recoverable=False,
)
NO_PARENT = RunError(
    code="parent_not_found",
    message="The run to change is no longer available. Ask the question again.",
    recoverable=False,
)


class _Emitter:
    def __init__(self, run_id: str, clock: Clock, sleep: Sleep, speed: float) -> None:
        self.run_id = run_id
        self.started = clock()
        self._clock = clock
        self._sleep = sleep
        self._speed = speed
        self._seq = 0

    async def emit(self, payload: EventPayload, delay_s: float = 0.0) -> RunEvent:
        await self._sleep(delay_s * self._speed)
        self._seq += 1
        return RunEvent(run_id=self.run_id, seq=self._seq, ts=self._clock(), event=payload)

    def elapsed_s(self) -> float:
        return round((self._clock() - self.started).total_seconds(), 3)


class FixtureOrchestrator:
    def __init__(
        self,
        kb: KnowledgeBase,
        engine: FixtureEngine,
        settings: Settings,
        clock: Clock = utc_now,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._kb = kb
        self._engine = engine
        self._settings = settings
        self._clock = clock
        self._sleep = sleep

    def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        emitter = _Emitter(request.run_id, self._clock, self._sleep, self._settings.replay_speed)
        if request.parent_run_id is not None:
            return self._fork(request, request.parent_run_id, emitter)
        return self._ask(request, emitter)

    def _budget(self) -> Budget:
        return Budget(
            cost_cap_usd=self._settings.cost_cap_usd,
            max_agents=4,
            max_searches_per_agent=8,
            round_deadline_s=60.0,
            max_rounds=2,
        )

    def _started(self, request: RunRequest) -> RunStarted:
        return RunStarted(
            question=request.question,
            mode=ResearchMode.OFFLINE,
            parent_run_id=request.parent_run_id,
            budget=self._budget(),
        )

    async def _ask(self, request: RunRequest, out: _Emitter) -> AsyncIterator[RunEvent]:
        yield await out.emit(self._started(request))
        shock = parse_question(request.question, self._kb)
        if shock is None:
            yield await out.emit(UNSUPPORTED, 0.4)
            return
        yield await out.emit(ShockParsed(shock=shock, notes=[]), 0.6)
        built = self._engine.build_spec(shock, self._kb, request.run_id)
        spec = restamp(with_assumptions(built, shock), request.run_id, 1, built.created_at)
        self._kb.save_spec(spec)
        v0 = self._simulate(spec, Stage.V0, 0, None)
        yield await out.emit(SimSnapshot(snapshot=v0), 1.2)
        async for event in self._research(spec, v0, request, out):
            yield event

    async def _research(
        self, spec: ScenarioSpec, v0: Snapshot, request: RunRequest, out: _Emitter
    ) -> AsyncIterator[RunEvent]:
        coverage = self._engine.coverage(spec)
        yield await out.emit(slot_status(coverage), 0.3)
        round_ = Round(spec=spec)
        research_round(round_, coverage, self._kb, self._clock())
        async for event in self._play(round_, out):
            yield event
        spec_v2 = restamp(round_.spec, request.run_id, 2, spec.created_at)
        self._kb.save_spec(spec_v2)
        v1 = self._simulate(spec_v2, Stage.V1, 1, v0)
        yield await out.emit(SimSnapshot(snapshot=v1), 0.8)
        yield await out.emit(self._diff((spec, v0), (spec_v2, v1)))
        gap = Round(spec=spec_v2, searches=round_.searches)
        gap_round(gap, self._engine.coverage(spec_v2))
        async for event in self._play(gap, out):
            yield event
        final_spec = restamp(gap.spec, request.run_id, 3, spec.created_at)
        yield await out.emit(self._judgement(final_spec, []), 0.4)
        async for event in self._finish(final_spec, (spec_v2, v1), request, out, gap.searches):
            yield event

    async def _play(self, round_: Round, out: _Emitter) -> AsyncIterator[RunEvent]:
        for step in round_.steps:
            payload = step.payload
            if isinstance(payload, EdgeUpdated):
                self._kb.upsert_edge(payload.edge)
            yield await out.emit(payload, step.delay_s)

    async def _finish(
        self,
        spec: ScenarioSpec,
        previous: Pair,
        request: RunRequest,
        out: _Emitter,
        searches: int,
    ) -> AsyncIterator[RunEvent]:
        self._kb.save_spec(spec)
        final = self._simulate(spec, Stage.FINAL, 2, previous[1])
        yield await out.emit(SimSnapshot(snapshot=final), 1.2)
        yield await out.emit(self._diff(previous, (spec, final)))
        entry = self._kb.ledger_append(
            ledger_entry(final, request.question, ResearchMode.OFFLINE, self._clock())
        )
        done = RunDone(
            final_version=final.version,
            ledger_id=entry.ledger_id,
            cost_usd=0.0,
            duration_s=out.elapsed_s(),
            searches=searches,
            unfilled_slot_ids=list(final.meta.unfilled_slot_ids),
        )
        yield await out.emit(done, 0.2)

    async def _fork(
        self, request: RunRequest, parent_run_id: str, out: _Emitter
    ) -> AsyncIterator[RunEvent]:
        yield await out.emit(self._started(request))
        try:
            parent = self._kb.load_spec(parent_run_id)
        except NotFoundError:
            yield await out.emit(NO_PARENT, 0.2)
            return
        target = self._kb.get_entity(parent.shock.target_id)
        try:
            shock = apply_overrides(parent.shock, request.assumption_overrides, target)
        except ValidationFailed as error:
            invalid = RunError(code="validation_failed", message=str(error), recoverable=False)
            yield await out.emit(invalid, 0.2)
            return
        yield await out.emit(ShockParsed(shock=shock, notes=[]), 0.2)
        forked = with_assumptions(parent, shock)
        spec = restamp(forked, request.run_id, parent.spec_version + 1, parent.created_at)
        self._kb.save_spec(spec)
        yield await out.emit(self._judgement(parent, [JudgementFlag.FROM_PARENT_RUN]), 0.1)
        final = self._simulate(spec, Stage.FINAL, 0, None)
        yield await out.emit(SimSnapshot(snapshot=final), 0.4)
        entry = self._kb.ledger_append(
            ledger_entry(final, request.question, ResearchMode.OFFLINE, self._clock())
        )
        done = RunDone(
            final_version=final.version,
            ledger_id=entry.ledger_id,
            cost_usd=0.0,
            duration_s=out.elapsed_s(),
            searches=0,
            unfilled_slot_ids=list(final.meta.unfilled_slot_ids),
        )
        yield await out.emit(done)

    def _judgement(self, spec: ScenarioSpec, flags: list[JudgementFlag]) -> JudgementAdded:
        judged = fake_judgement_set(spec, self._kb)
        return JudgementAdded(
            judgement_set_key=judged.key,
            links=judged.links,
            sector=judged.sector,
            flags=[*judged.flags, *flags],
        )

    def _simulate(
        self, spec: ScenarioSpec, stage: Stage, version: int, previous: Snapshot | None
    ) -> Snapshot:
        runs = self._settings.final_runs if stage == Stage.FINAL else self._settings.v0_runs
        snapshot = self._engine.simulate(spec, stage, version, runs, previous)
        self._kb.save_snapshot(snapshot)
        return snapshot

    def _diff(self, previous: Pair, current: Pair) -> SimDiff:
        return SimDiff(
            from_version=previous[1].version,
            to_version=current[1].version,
            changes=self._engine.diff(previous[0], previous[1], current[0], current[1]),
        )
