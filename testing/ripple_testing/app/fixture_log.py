import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ripple_contracts.models import RunEvent, RunRequest
from ripple_contracts.settings import Settings
from ripple_testing import InMemoryKB
from ripple_testing.app.fixture_engine import FixtureEngine
from ripple_testing.app.fixture_orchestrator import FixtureOrchestrator

FIXTURE_RUN_ID = "run_0000000000a1"
FIXTURE_QUESTION = "What if Nvidia's CEO left?"
FIXTURE_START = datetime(2026, 12, 4, 18, 30, tzinfo=UTC)


class SteppingClock:
    def __init__(self, start: datetime, step: timedelta) -> None:
        self._now = start
        self._step = step

    def __call__(self) -> datetime:
        current = self._now
        self._now += self._step
        return current


async def _no_wait(_: float) -> None:
    await asyncio.sleep(0)


async def record_events(question: str, run_id: str) -> list[RunEvent]:
    settings = Settings(replay_speed=0.0, _env_file=None)
    kb = InMemoryKB()
    clock = SteppingClock(FIXTURE_START, timedelta(milliseconds=250))
    orchestrator = FixtureOrchestrator(kb, FixtureEngine(), settings, clock=clock, sleep=_no_wait)
    request = RunRequest(run_id=run_id, question=question)
    return [event async for event in orchestrator.run(request)]


def to_jsonl(events: list[RunEvent]) -> str:
    return "".join(event.model_dump_json() + "\n" for event in events)


def write_fixture(path: Path) -> int:
    events = asyncio.run(record_events(FIXTURE_QUESTION, FIXTURE_RUN_ID))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_jsonl(events), "utf-8")
    return len(events)


def read_fixture(path: Path) -> list[RunEvent]:
    lines = path.read_text("utf-8").splitlines()
    return [RunEvent.model_validate_json(line) for line in lines if line.strip()]
