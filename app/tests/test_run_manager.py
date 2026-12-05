import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from app_support import Runs, client_for, fake_settings

from ripple_app.api.app import create_app
from ripple_app.container import Container
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import Budget, RunEvent, RunRequest, RunStarted
from ripple_contracts.protocols import Orchestrator
from ripple_contracts.settings import Settings
from ripple_testing.app.container import build_fake_container

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def _started(request: RunRequest) -> RunEvent:
    payload = RunStarted(
        question=request.question,
        mode=ResearchMode.OFFLINE,
        parent_run_id=None,
        budget=Budget(
            cost_cap_usd=1.0,
            max_agents=1,
            max_searches_per_agent=1,
            round_deadline_s=1.0,
            max_rounds=1,
        ),
    )
    return RunEvent(run_id=request.run_id, seq=1, ts=NOW, event=payload)


class BlockingOrchestrator:
    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        yield _started(request)
        await self.release.wait()


class FailingOrchestrator:
    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        yield _started(request)
        raise ValueError("boom")


class ShortOrchestrator:
    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        yield _started(request)


def _builder(orchestrator: Orchestrator) -> Callable[[Settings], Container]:
    def build(settings: Settings) -> Container:
        return replace(build_fake_container(settings), orchestrator=orchestrator)

    return build


def test_third_concurrent_run_is_429(tmp_path: Path) -> None:
    app = create_app(fake_settings(tmp_path), build=_builder(BlockingOrchestrator()))
    with client_for(app) as client:
        helper = Runs(client)
        helper.start()
        helper.start()
        response = client.post("/api/runs", json={"question": "What if Nvidia's CEO left?"})
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "too_many_runs"


def test_unhandled_error_becomes_run_error(tmp_path: Path) -> None:
    app = create_app(fake_settings(tmp_path), build=_builder(FailingOrchestrator()))
    with client_for(app) as client:
        helper = Runs(client)
        run_id = helper.start()
        assert helper.wait(run_id) == "error"
        frames = helper.frames(run_id)
        assert Runs.types(frames) == ["run.started", "run.error"]
        assert '"internal_error"' in frames[-1]["data"]
        assert "boom" not in frames[-1]["data"]


def test_orchestrator_that_stops_early_is_incomplete(tmp_path: Path) -> None:
    app = create_app(fake_settings(tmp_path), build=_builder(ShortOrchestrator()))
    with client_for(app) as client:
        helper = Runs(client)
        run_id = helper.start()
        assert helper.wait(run_id) == "error"
        assert '"run_incomplete"' in helper.frames(run_id)[-1]["data"]


def test_heartbeat_ping_while_waiting(tmp_path: Path) -> None:
    blocking = BlockingOrchestrator()
    app = create_app(fake_settings(tmp_path), build=_builder(blocking), heartbeat_s=0.01)
    with client_for(app) as client:
        run_id = Runs(client).start()
        with client.stream("GET", f"/api/runs/{run_id}/events") as response:
            chunks = response.iter_text()
            seen = ""
            while "event: ping" not in seen:
                seen += next(chunks)
        assert "event: run.started" in seen
