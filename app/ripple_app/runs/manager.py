import asyncio
import sqlite3
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import datetime
from functools import partial

import structlog

from ripple_app.errors import ApiError, RunLimitError
from ripple_app.log import get_logger
from ripple_app.runs.clock import Clock, utc_now
from ripple_app.runs.events import ends_run
from ripple_app.runs.ids import new_run_id
from ripple_app.runs.store import RunStore
from ripple_contracts.enums import ResearchMode
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import (
    EventPayload,
    RunDone,
    RunError,
    RunEvent,
    RunRequest,
    RunStarted,
    RunSummary,
    ShockParsed,
    SimSnapshot,
)
from ripple_contracts.protocols import Orchestrator

MAX_ACTIVE_RUNS = 2
INTERRUPTED = RunError(
    code="interrupted",
    message="The server stopped while this question was running. Ask it again.",
    recoverable=False,
)
FAILED = RunError(
    code="internal_error",
    message="Something went wrong while running this question.",
    recoverable=False,
)
INCOMPLETE = RunError(
    code="run_incomplete",
    message="The run ended before it finished.",
    recoverable=False,
)

type Channel = asyncio.Queue[RunEvent | None]


class RunManager:
    def __init__(
        self,
        store: RunStore,
        orchestrator: Orchestrator,
        mode: ResearchMode,
        clock: Clock = utc_now,
        max_active: int = MAX_ACTIVE_RUNS,
    ) -> None:
        self._store = store
        self._orchestrator = orchestrator
        self._mode = mode
        self._clock = clock
        self._max_active = max_active
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._channels: dict[str, list[Channel]] = {}
        self._draining: set[asyncio.Task[None]] = set()
        self._log = get_logger("ripple_app.runs")

    def recover(self) -> list[str]:
        stale = self._store.running_run_ids()
        for run_id in stale:
            self._record_safely(run_id, INTERRUPTED)
        return stale

    def start(
        self, question: str, parent_run_id: str | None, overrides: dict[str, str]
    ) -> RunSummary:
        if len(self._tasks) >= self._max_active:
            raise RunLimitError(self._max_active)
        asked = self._question(question, parent_run_id)
        run = RunSummary(
            run_id=new_run_id(),
            question=asked,
            title=asked,
            status="running",
            stage=None,
            n_runs=None,
            created_at=self._clock(),
            research_mode=self._mode,
        )
        self._store.create_run(run, parent_run_id)
        request = RunRequest(
            run_id=run.run_id,
            question=asked,
            parent_run_id=parent_run_id,
            assumption_overrides=overrides,
        )
        self._channels[run.run_id] = []
        task = asyncio.create_task(self._drive(request))
        task.add_done_callback(partial(self._finished, run.run_id))
        self._tasks[run.run_id] = task
        return run

    def is_live(self, run_id: str) -> bool:
        return run_id in self._tasks

    def active_count(self) -> int:
        return len(self._tasks)

    def subscriber_count(self, run_id: str) -> int:
        return len(self._channels.get(run_id, []))

    def subscribe(self, run_id: str) -> Channel | None:
        channels = self._channels.get(run_id)
        if channels is None:
            return None
        queue: Channel = asyncio.Queue()
        channels.append(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: Channel) -> None:
        channels = self._channels.get(run_id, [])
        if queue in channels:
            channels.remove(queue)

    async def wait(self, run_id: str) -> None:
        task = self._tasks.get(run_id)
        if task is not None:
            await asyncio.shield(task)

    def visible(self, run: RunSummary) -> RunSummary:
        if run.status == "running" and run.run_id not in self._tasks:
            return run.model_copy(update={"status": "error"})
        return run

    def interrupt_all(self) -> list[str]:
        tasks = {run_id: task for run_id, task in self._tasks.items() if not task.done()}
        for task in tasks.values():
            task.cancel()
            self._draining.add(task)
            task.add_done_callback(self._draining.discard)
        for run_id in tasks:
            try:
                self._record_safely(run_id, INTERRUPTED)
            finally:
                self._close(run_id)
        return list(tasks)

    async def shutdown(self) -> None:
        self.interrupt_all()
        await asyncio.gather(*self._draining, return_exceptions=True)

    def _question(self, question: str, parent_run_id: str | None) -> str:
        asked = question.strip()
        if parent_run_id is not None:
            parent = self._parent_question(parent_run_id)
            asked = asked or parent
        if not asked:
            raise ApiError(400, "empty_question", "Type a what-if question first.")
        return asked

    def _parent_question(self, parent_run_id: str) -> str:
        try:
            return self._store.get_run(parent_run_id).question
        except NotFoundError as error:
            raise ApiError(404, "not_found", f"No run {parent_run_id}.") from error

    async def _drive(self, request: RunRequest) -> None:
        run_id = request.run_id
        structlog.contextvars.bind_contextvars(run_id=run_id)
        self._log.info("run_started", question=request.question)
        finished = await self._consume(run_id, self._orchestrator.run(request))
        if not finished:
            self._record(run_id, INCOMPLETE)

    def _finished(self, run_id: str, task: asyncio.Task[None]) -> None:
        try:
            if task.cancelled():
                self._log.info("run_cancelled", run_id=run_id)
            elif task.exception() is not None:
                self._log.error("run_failed", run_id=run_id, exc_info=task.exception())
                self._record_safely(run_id, FAILED)
        finally:
            self._close(run_id)

    async def _consume(self, run_id: str, events: AsyncIterator[RunEvent]) -> bool:
        try:
            async for event in events:
                self._record(run_id, event.event, event.ts)
                if ends_run(event.event):
                    return True
            return False
        finally:
            if isinstance(events, AsyncGenerator):
                await events.aclose()

    def _record_safely(self, run_id: str, payload: RunError) -> None:
        try:
            self._record(run_id, payload)
        except sqlite3.Error as error:
            self._log.error("record_failed", run_id=run_id, code=payload.code, error=str(error))
            self._mark_failed(run_id)

    def _mark_failed(self, run_id: str) -> None:
        try:
            self._store.finish(run_id, "error", self._clock(), 0.0)
        except sqlite3.Error as error:
            self._log.error("finish_failed", run_id=run_id, error=str(error))

    def _record(self, run_id: str, payload: EventPayload, ts: datetime | None = None) -> None:
        seq = self._store.last_seq(run_id) + 1
        event = RunEvent(run_id=run_id, seq=seq, ts=ts or self._clock(), event=payload)
        self._store.append_event(event)
        for queue in self._channels.get(run_id, []):
            queue.put_nowait(event)
        self._apply(run_id, payload)

    def _apply(self, run_id: str, payload: EventPayload) -> None:
        if isinstance(payload, RunStarted):
            self._store.set_mode(run_id, payload.mode)
        elif isinstance(payload, ShockParsed):
            self._store.set_title(run_id, payload.shock.title)
        elif isinstance(payload, SimSnapshot):
            snapshot = payload.snapshot
            self._store.set_progress(run_id, snapshot.stage, snapshot.n_runs)
        elif isinstance(payload, RunDone):
            self._store.finish(run_id, "done", self._clock(), payload.cost_usd)
        elif isinstance(payload, RunError) and ends_run(payload):
            self._store.finish(run_id, "error", self._clock(), 0.0)
            self._log.warning("run_error", code=payload.code)

    def _close(self, run_id: str) -> None:
        self._tasks.pop(run_id, None)
        for queue in self._channels.pop(run_id, []):
            queue.put_nowait(None)
