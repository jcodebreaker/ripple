import json

from app_support import Runs
from fastapi.testclient import TestClient

from ripple_app.api.sse import format_event, is_terminal, resume_point
from ripple_contracts.models import RunError, RunEvent


def test_events_arrive_in_order_with_ids(runs: Runs) -> None:
    run_id = runs.start()
    frames = runs.frames(run_id)
    seqs = [int(f["id"]) for f in frames]
    assert seqs == list(range(1, len(frames) + 1))
    types = runs.types(frames)
    assert types[:3] == ["run.started", "shock.parsed", "sim.snapshot"]
    assert types[-3:] == ["sim.snapshot", "sim.diff", "run.done"]
    for frame in frames:
        data = RunEvent.model_validate_json(frame["data"])
        assert frame["event"] == data.event.type
        assert data.run_id == run_id


def test_resume_with_last_event_id_has_no_gaps_or_duplicates(runs: Runs) -> None:
    run_id = runs.finished()
    full = runs.frames(run_id)
    head = full[:10]
    tail = runs.frames(run_id, headers={"Last-Event-ID": head[-1]["id"]})
    assert [f["id"] for f in head + tail] == [f["id"] for f in full]


def test_resume_with_after_query(runs: Runs) -> None:
    run_id = runs.finished()
    tail = runs.frames(run_id, "?after=40")
    assert int(tail[0]["id"]) == 41


def test_late_subscriber_gets_full_log_and_stream_closes(runs: Runs) -> None:
    run_id = runs.finished()
    frames = runs.frames(run_id)
    assert runs.types(frames)[-1] == "run.done"
    assert len(frames) == 45


def test_live_subscriber_during_run(client: TestClient, runs: Runs) -> None:
    run_id = runs.start()
    frames = runs.frames(run_id)
    assert runs.types(frames)[-1] == "run.done"
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"


def test_unknown_run_stream_is_404(client: TestClient) -> None:
    assert client.get("/api/runs/run_nothere/events").status_code == 404


def test_format_and_helpers() -> None:
    line = (
        '{"run_id":"run_1","seq":3,"ts":"2026-12-04T18:31:07Z",'
        '"event":{"type":"run.error","code":"x","message":"m","recoverable":true}}'
    )
    event = RunEvent.model_validate_json(line)
    text = format_event(event)
    assert text.startswith("id: 3\nevent: run.error\ndata: {")
    assert text.endswith("\n\n")
    assert json.loads(text.split("data: ", 1)[1])["seq"] == 3
    assert not is_terminal(event)
    fatal = event.model_copy(update={"event": RunError(code="x", message="m", recoverable=False)})
    assert is_terminal(fatal)
    assert resume_point("7", 2) == 7
    assert resume_point(None, 2) == 2
    assert resume_point("junk", None) == 0
