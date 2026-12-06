import json
from pathlib import Path

import anthropic
import httpx2

from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import RunRequest, RunStarted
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


async def test_live_run_with_stub_transport_records_a_fixture(tmp_path: Path) -> None:
    replies = [SHOCK, PLAN]
    models: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        models.append(body["model"])
        if str(body["system"][0]["text"]).startswith(JUDGE_SYSTEM):
            return reply(NO_READINGS, body["model"])
        return reply(replies.pop(0))

    def client() -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(handler)
        return anthropic.AsyncAnthropic(
            api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
        )

    orchestrator = create_orchestrator(
        InMemoryKB(),
        create_engine(),
        make_viewer(),
        FakeFilingSource(tmp_path),
        live_settings(tmp_path),
        clock=FakeClock(),
        credentials=lambda: True,
        client_factory=client,
    )
    request = RunRequest(run_id="run_0000000000f1", question="What if AMD's CEO left?")
    events = [e async for e in orchestrator.run(request)]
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
