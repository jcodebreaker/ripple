from collections.abc import Mapping
from pathlib import Path

import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.models import RunEvent, RunRequest
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_testing import FakeFilingSource
from ripple_testing.research import FIXTURES, FakeClock, Runner, research_kb


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def offline_settings(tmp_path: Path) -> Settings:
    return Settings(
        research_mode="offline",
        replay_speed=0.0,
        docs_dir=tmp_path,
        v0_runs=200,
        final_runs=400,
    )


@pytest.fixture
def run_question(offline_settings: Settings, clock: FakeClock, tmp_path: Path) -> Runner:
    async def runner(
        question: str,
        kb: KnowledgeBase | None = None,
        settings: Settings | None = None,
        run_id: str = "run_00000000000a",
        parent_run_id: str | None = None,
        overrides: Mapping[str, str] | None = None,
    ) -> list[RunEvent]:
        orchestrator = create_orchestrator(
            kb or research_kb(),
            create_engine(),
            SnapshotViewer(),
            FakeFilingSource(tmp_path),
            settings or offline_settings,
            clock=clock,
            fixture_root=FIXTURES,
            credentials=lambda: False,
        )
        request = RunRequest(
            run_id=run_id,
            question=question,
            parent_run_id=parent_run_id,
            assumption_overrides=dict(overrides or {}),
        )
        return [event async for event in orchestrator.run(request)]

    return runner
