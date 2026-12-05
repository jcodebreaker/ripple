import json
from pathlib import Path

from app_support import Runs
from fastapi.testclient import TestClient

from ripple_contracts.hashing import claim_id
from ripple_contracts.models import EvidenceAdded, RunEvent, SimSnapshot, Snapshot
from ripple_testing.app.fixture_log import (
    FIXTURE_QUESTION,
    FIXTURE_RUN_ID,
    read_fixture,
    record_events,
    to_jsonl,
)

FIXTURE = Path(__file__).parent / "fixtures" / "run_nvda.jsonl"


def _types(events: list[RunEvent]) -> list[str]:
    return [e.event.type for e in events]


async def test_committed_fixture_matches_the_orchestrator() -> None:
    events = await record_events(FIXTURE_QUESTION, FIXTURE_RUN_ID)
    assert to_jsonl(events) == FIXTURE.read_text("utf-8")


def test_fixture_follows_the_pipeline_order() -> None:
    events = read_fixture(FIXTURE)
    types = _types(events)
    assert types[:4] == ["run.started", "shock.parsed", "sim.snapshot", "slot.status"]
    assert types[-3:] == ["sim.snapshot", "sim.diff", "run.done"]
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    snapshots = [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)]
    assert [s.stage for s in snapshots] == ["v0", "v1", "final"]
    assert [s.preliminary for s in snapshots] == [True, True, False]
    accepted = [e.event for e in events if e.event.type == "evidence.added"]
    assert any(not a.accepted for a in accepted if a.type == "evidence.added")
    assert "player.policy" in types
    assert "edge.updated" in types


def _final(client: TestClient, run_id: str) -> Snapshot:
    return Snapshot.model_validate(client.get(f"/api/runs/{run_id}/snapshots/latest").json())


def test_unsupported_question_ends_with_typed_error(client: TestClient, runs: Runs) -> None:
    run_id = runs.start("What if oil hits $120?")
    assert runs.wait(run_id) == "error"
    frames = runs.frames(run_id)
    assert runs.types(frames) == ["run.started", "run.error"]
    error = json.loads(frames[-1]["data"])["event"]
    assert error["code"] == "unsupported_question"
    assert not error["recoverable"]


def test_fork_changes_numbers_and_is_short(client: TestClient, runs: Runs) -> None:
    parent = runs.finished()
    response = client.post(
        "/api/runs",
        json={"parent_run_id": parent, "assumption_overrides": {"onset": "planned"}},
    )
    assert response.status_code == 202
    fork = response.json()["run_id"]
    assert runs.wait(fork) == "done"
    assert runs.types(runs.frames(fork)) == [
        "run.started",
        "shock.parsed",
        "sim.snapshot",
        "run.done",
    ]
    before = _final(client, parent).nodes[0].effect.p50[-1]
    after = _final(client, fork).nodes[0].effect.p50[-1]
    assert abs(after) < abs(before)


def test_fork_of_unknown_parent_is_404(client: TestClient) -> None:
    response = client.post("/api/runs", json={"parent_run_id": "run_nope"})
    assert response.status_code == 404


def test_spend_cut_question_runs(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished("What if Microsoft cut data-center spending by 30%?")
    snapshot = _final(client, run_id)
    assert snapshot.hub_id == "msft"
    assert snapshot.meta.title == "What if Microsoft cut spending by 30%?"


def test_same_question_twice_gives_identical_final_numbers(client: TestClient, runs: Runs) -> None:
    first = _final(client, runs.finished())
    second = _final(client, runs.finished())
    assert [n.effect.p50 for n in first.nodes] == [n.effect.p50 for n in second.nodes]


def test_rejected_evidence_uses_the_contract_claim_id() -> None:
    added = [e.event for e in read_fixture(FIXTURE) if isinstance(e.event, EvidenceAdded)]
    rejected = [e for e in added if not e.accepted]
    assert rejected
    for item in rejected:
        claim = item.evidence.claim
        span = (claim.span_start, claim.span_end)
        expected = claim_id(claim.doc_id, span, item.slot_id, claim.quote)
        assert item.evidence.evidence_id == claim.claim_id == expected
