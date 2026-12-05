import asyncio
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from ripple_app.runs.store import RunStore
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import (
    Budget,
    EventPayload,
    NarrativeDelta,
    RunDone,
    RunEvent,
    RunRequest,
    RunStarted,
    TextTemplate,
)

NOW = datetime(2026, 12, 4, tzinfo=UTC)
BUDGET = Budget(
    cost_cap_usd=1.0, max_agents=1, max_searches_per_agent=1, round_deadline_s=1.0, max_rounds=1
)


def started(question: str) -> RunStarted:
    return RunStarted(
        question=question, mode=ResearchMode.OFFLINE, parent_run_id=None, budget=BUDGET
    )


def note(i: int) -> NarrativeDelta:
    return NarrativeDelta(text=TextTemplate(text=f"step {i}"))


DONE = RunDone(
    final_version=0, ledger_id=None, cost_usd=0.0, duration_s=0.0, searches=0, unfilled_slot_ids=[]
)


def wrap(run_id: str, seq: int, payload: EventPayload) -> RunEvent:
    return RunEvent(run_id=run_id, seq=seq, ts=NOW, event=payload)


class Stepper:
    def __init__(self, total: int) -> None:
        self.total = total
        self.gates: dict[str, asyncio.Queue[None]] = {}

    def gate(self, question: str) -> asyncio.Queue[None]:
        return self.gates.setdefault(question, asyncio.Queue())

    def release(self, count: int, question: str = "q") -> None:
        for _ in range(count):
            self.gate(question).put_nowait(None)

    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        gate = self.gate(request.question)
        yield wrap(request.run_id, 1, started(request.question))
        for i in range(2, self.total):
            await gate.get()
            yield wrap(request.run_id, i, note(i))
        await gate.get()
        yield wrap(request.run_id, self.total, DONE)


class SlowCleanup:
    def __init__(self) -> None:
        self.cleaned = False

    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        try:
            yield wrap(request.run_id, 1, started(request.question))
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)
            self.cleaned = True


class BrokenStore(RunStore):
    def append_event(self, event: RunEvent) -> None:
        raise sqlite3.OperationalError("database or disk is full")


class DeadStore(BrokenStore):
    def finish(self, run_id: str, status: str, at: datetime, cost_usd: float) -> None:
        raise sqlite3.OperationalError("database is locked")


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


async def take(stream: AsyncIterator[str], count: int) -> list[int]:
    seqs: list[int] = []
    async for frame in stream:
        if frame.startswith("id: "):
            seqs.append(int(frame.split("\n", 1)[0][4:]))
        if len(seqs) == count:
            break
    return seqs


async def collect(stream: AsyncIterator[str]) -> list[str]:
    return [frame async for frame in stream]
