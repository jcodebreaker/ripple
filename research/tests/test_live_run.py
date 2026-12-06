import json
from pathlib import Path

import anthropic
import httpx2

from ripple_contracts.enums import AgentRole, AgentState, JudgementFlag, ResearchMode
from ripple_contracts.models import AgentStatus, JudgementAdded, RunEvent, RunRequest, RunStarted
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.backends.fixtures import load_manifest
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import FakeClock, make_viewer

SHOCK = {
    "shock_class": "key_person_departure",
    "target_name": "Advanced Micro Devices",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": ["Assumed a sudden exit."],
}
PLAN: dict[str, list[object]] = {"assignments": []}
JUDGE_SYSTEM = "You are the link judge"
NO_READINGS: dict[str, object] = {"links": [], "sector": None}


def reply(payload: object, model: str = "stub") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_live",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": json.dumps(payload)}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 200, "output_tokens": 40},
        },
    )


def live_settings(tmp_path: Path) -> Settings:
    return Settings(
        research_mode="live",
        replay_speed=0.0,
        record_fixture_dir=tmp_path / "recorded",
        v0_runs=100,
        final_runs=200,
    )


class Stub:
    def __init__(self, judge_reply: dict[str, object]) -> None:
        self.replies: list[object] = [SHOCK, PLAN]
        self.models: list[str] = []
        self.judge_reply = judge_reply

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.models.append(body["model"])
        if str(body["system"][0]["text"]).startswith(JUDGE_SYSTEM):
            return reply(self.judge_reply, body["model"])
        return reply(self.replies.pop(0))

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(self.handler)
        return anthropic.AsyncAnthropic(
            api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
        )


async def live_run(
    stub: Stub,
    kb: InMemoryKB,
    settings: Settings,
    tmp_path: Path,
    run_id: str = "run_0000000000f1",
    overrides: dict[str, str] | None = None,
) -> list[RunEvent]:
    orchestrator = create_orchestrator(
        kb,
        create_engine(),
        make_viewer(),
        FakeFilingSource(tmp_path),
        settings,
        clock=FakeClock(),
        credentials=lambda: True,
        client_factory=stub.client,
    )
    request = RunRequest(
        run_id=run_id,
        question="What if AMD's CEO left?",
        parent_run_id=None if overrides is None else "run_0000000000f1",
        assumption_overrides=overrides or {},
    )
    return [e async for e in orchestrator.run(request)]


async def test_live_run_with_stub_transport_records_a_fixture(tmp_path: Path) -> None:
    stub = Stub(NO_READINGS)
    events = await live_run(stub, InMemoryKB(), live_settings(tmp_path), tmp_path)
    models = stub.models
    started = events[0].event
    assert isinstance(started, RunStarted)
    assert started.mode == ResearchMode.LIVE
    assert models == ["claude-sonnet-5-5", "claude-opus-5-5", *["claude-opus-5-5"] * 3]
    assert events[-1].event.type == "run.done"
    manifest = load_manifest(tmp_path / "recorded" / "amd_key_person_departure")
    assert [c.key for c in manifest.calls] == [
        "structurer:0:0",
        "planner:1:0",
        "link_judge:0:0",
        "link_judge:0:1",
        "link_judge:0:2",
    ]
    assert manifest.recorded_with == "live recording"


async def test_the_judge_stops_at_its_reserve_and_says_so(tmp_path: Path) -> None:
    stub = Stub(NO_READINGS)
    settings = live_settings(tmp_path).model_copy(update={"judge_reserve_usd": 0.01})
    events = await live_run(stub, InMemoryKB(), settings, tmp_path)
    assert stub.models == ["claude-sonnet-5-5", "claude-opus-5-5"]
    added = [e.event for e in events if isinstance(e.event, JudgementAdded)]
    assert [a.flags for a in added] == [[JudgementFlag.JUDGE_BUDGET]]
    assert all(link.flags == [JudgementFlag.JUDGE_BUDGET] for link in added[0].links)
    judge = [e.event for e in events if isinstance(e.event, AgentStatus)]
    judge = [s for s in judge if s.role is AgentRole.LINK_JUDGE]
    assert [(s.state, s.cost_usd) for s in judge] == [(AgentState.STOPPED, 0.0)]
    assert events[-1].event.type == "run.done"


async def test_a_live_fork_records_its_own_judge_calls(tmp_path: Path) -> None:
    kb = InMemoryKB()
    settings = live_settings(tmp_path)
    await live_run(Stub(NO_READINGS), kb, settings, tmp_path)
    sector = {
        "call": "with_hub",
        "strength": "typical",
        "confidence": "low",
        "rationale": "Chip stocks tend to move with AMD on this kind of news.",
        "passage_ids": ["sp1"],
    }
    fork = Stub({"links": [], "sector": sector})
    events = await live_run(fork, kb, settings, tmp_path, "run_0000000000f2", {"onset": "planned"})
    assert fork.models == ["claude-opus-5-5"] * 3
    assert events[-1].event.type == "run.done"
    manifest = load_manifest(tmp_path / "recorded" / "amd_key_person_departure")
    keys = [c.key for c in manifest.calls]
    assert keys == ["structurer:0:0", "planner:1:0", *[f"link_judge:0:{k}" for k in range(3)]]
    judged = [c.output for c in manifest.calls if c.key.startswith("link_judge")]
    assert all(output["sector"] == sector for output in judged)
