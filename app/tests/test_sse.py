import json

from app_support import Runs
from fastapi.testclient import TestClient

from ripple_contracts.models import RunEvent


def test_events_arrive_in_order_with_ids(runs: Runs) -> None:
    run_id = runs.start()
    frames = runs.frames(run_id)
    seqs = [int(f["id"]) for f in frames]
    assert seqs == list(range(1, len(frames) + 1))
    types = runs.types(frames)
    assert types[:3] == ["run.started", "shock.parsed", "sim.snapshot"]
    assert types[-3:] == ["sim.snapshot", "sim.diff", "run.done"]
    for frame in frames:
        data = json.loads(frame["data"])
        assert frame["event"] == data["event"]["type"]
        assert data["run_id"] == run_id
        if frame["event"] != "judgement.added":
            RunEvent.model_validate(data)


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


def test_live_and_late_subscribers_see_the_whole_run(client: TestClient, runs: Runs) -> None:
    run_id = runs.start()
    live = runs.frames(run_id)
    assert runs.types(live)[-1] == "run.done"
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"
    late = runs.frames(run_id)
    assert [f["id"] for f in late] == [f["id"] for f in live]
    assert runs.types(late)[-1] == "run.done"


def test_unknown_run_stream_is_404(client: TestClient) -> None:
    assert client.get("/api/runs/run_nothere/events").status_code == 404
