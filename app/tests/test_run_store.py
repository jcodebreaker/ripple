from datetime import UTC, datetime
from pathlib import Path

import pytest
from app_support import Runs, client_for, fake_settings

from ripple_app.main import create_app
from ripple_app.run_store import RunStore
from ripple_contracts.enums import ResearchMode, Stage
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import RunDone, RunEvent, RunSummary

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def _summary(run_id: str) -> RunSummary:
    return RunSummary(
        run_id=run_id,
        question="q",
        title="q",
        status="running",
        stage=None,
        n_runs=None,
        created_at=NOW,
        research_mode=ResearchMode.OFFLINE,
    )


def test_events_persist_across_connections(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = RunStore(path)
    store.create_run(_summary("run_a"), None)
    done = RunDone(
        final_version=2,
        ledger_id=None,
        cost_usd=0.5,
        duration_s=1.0,
        searches=1,
        unfilled_slot_ids=[],
    )
    store.append_event(RunEvent(run_id="run_a", seq=1, ts=NOW, event=done))
    store.set_progress("run_a", Stage.FINAL, 10)
    store.finish("run_a", "done", NOW, 0.5)
    store.close()
    reopened = RunStore(path)
    assert reopened.last_seq("run_a") == 1
    assert reopened.events_after("run_a", 0)[0].event == done
    summary = reopened.get_run("run_a")
    assert (summary.status, summary.stage, summary.n_runs) == ("done", Stage.FINAL, 10)
    with pytest.raises(NotFoundError):
        reopened.get_run("run_b")


def test_restart_serves_finished_runs(tmp_path: Path) -> None:
    settings = fake_settings(tmp_path)
    with client_for(create_app(settings)) as first:
        run_id = Runs(first).finished()
        total = len(Runs(first).frames(run_id))
    with client_for(create_app(settings)) as second:
        helper = Runs(second)
        assert second.get("/api/runs").json()[0]["run_id"] == run_id
        assert len(helper.frames(run_id)) == total
        snapshot = second.get(f"/api/runs/{run_id}/snapshots/latest").json()
        assert snapshot["stage"] == "final"


def test_restart_marks_interrupted_runs(tmp_path: Path) -> None:
    settings = fake_settings(tmp_path)
    store = RunStore(tmp_path / "ripple_fakes.db")
    store.create_run(_summary("run_stale"), None)
    store.close()
    with client_for(create_app(settings)) as client:
        assert client.get("/api/runs/run_stale").json()["status"] == "error"
        frames = Runs(client).frames("run_stale")
        assert Runs.types(frames) == ["run.error"]
