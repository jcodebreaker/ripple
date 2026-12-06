import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path

import anthropic
import httpx2
import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import AgentState, SlotStatus, Stage
from ripple_contracts.models import (
    AgentStatus,
    RunError,
    RunEvent,
    RunRequest,
    ShockParsed,
    SimSnapshot,
    SlotStatusChanged,
)
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.backends.fixtures import load_manifest
from ripple_research.run import round as research_round_module
from ripple_testing import FakeFilingSource
from ripple_testing.research import (
    FIXTURES,
    NVDA_QUESTION,
    FakeClock,
    research_kb,
)

type Json = dict[str, object]
type Reply = Callable[[str, Json], Awaitable[httpx2.Response]]
SHOCK: Json = {
    "shock_class": "key_person_departure",
    "target_name": "NVIDIA",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": [],
}
PLAN = load_manifest(FIXTURES / "nvda_ceo_departure").calls[0].output
EMPTY_PLAN: Json = {"assignments": []}


def body(content: list[Json], stop: str = "end_turn", tokens: int = 1000) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": "stub",
            "content": content,
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {"input_tokens": tokens, "output_tokens": 100},
        },
    )


def answer(payload: object) -> httpx2.Response:
    return body([{"type": "text", "text": json.dumps(payload)}])


def search_call(index: int, tokens: int = 20_000) -> httpx2.Response:
    use: Json = {
        "type": "tool_use",
        "id": f"toolu_{index}",
        "name": "edgar_search",
        "input": {"query": f"q{index}", "forms": [], "company": "NVIDIA"},
    }
    return body([use], "tool_use", tokens)


class LiveRun:
    def __init__(self, tmp_path: Path, reply: Reply, cap: float = 5.0) -> None:
        self.tmp_path = tmp_path
        self.reply = reply
        self.calls = 0
        self.clock = FakeClock()
        self.kb = research_kb()
        self.settings = Settings(
            research_mode="live", replay_speed=0.0, cost_cap_usd=cap, v0_runs=100, final_runs=200
        )

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        payload = json.loads(request.content)
        system = payload["system"][0]["text"]
        await asyncio.sleep(0)
        return await self.reply(system, payload)

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(self.handle)
        return anthropic.AsyncAnthropic(
            api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
        )

    async def events(self) -> list[RunEvent]:
        orchestrator = create_orchestrator(
            self.kb,
            create_engine(),
            SnapshotViewer(),
            FakeFilingSource(self.tmp_path),
            self.settings,
            clock=self.clock,
            credentials=lambda: True,
            client_factory=self.client,
        )
        request = RunRequest(run_id="run_0000000000c1", question=NVDA_QUESTION)
        return [e async for e in orchestrator.run(request)]


def errors(events: list[RunEvent]) -> list[RunError]:
    return [e.event for e in events if isinstance(e.event, RunError)]


FINAL: dict[str, Json] = {
    "You are a link researcher": {"leads": []},
    "You are an analogue researcher": {"events": []},
    "You are a player profiler": {"rows": []},
}


async def research_reply(system: str, payload: Json) -> httpx2.Response:
    if system.startswith("You turn a what-if"):
        return answer(SHOCK)
    if system.startswith("You plan research"):
        return answer(PLAN if "Round: 1" in str(payload["messages"]) else EMPTY_PLAN)
    if "tools" not in payload or payload.get("tool_choice") == {"type": "none"}:
        return answer(next(v for k, v in FINAL.items() if system.startswith(k)))
    return search_call(len(str(payload["messages"])))


async def costly_reply(system: str, payload: Json) -> httpx2.Response:
    if "tools" in payload and payload.get("tool_choice") != {"type": "none"}:
        return search_call(len(str(payload["messages"])), 300_000)
    return await research_reply(system, payload)


async def paused_analogue_reply(system: str, payload: Json) -> httpx2.Response:
    tools_on = "tools" in payload and payload.get("tool_choice") != {"type": "none"}
    if system.startswith("You are an analogue researcher") and tools_on:
        return body([{"type": "text", "text": "p" * 300_000}], "pause_turn")
    if system.startswith(("You turn a what-if", "You plan research")):
        return await research_reply(system, payload)
    return answer(next(v for k, v in FINAL.items() if system.startswith(k)))


async def test_a_call_the_cap_cannot_cover_stops_only_that_agent(tmp_path: Path) -> None:
    events = await LiveRun(tmp_path, paused_analogue_reply, cap=0.8).events()
    assert errors(events) == []
    forced = "Done (the cost cap cannot cover another tool turn)"
    assert agent_details(events, "analogue_researcher") == [forced]
    assert agent_details(events, "link_researcher:1") == ["Done", "Done"]
    assert agent_details(events, "player_profiler") == ["Done"]
    assert events[-1].event.type == "run.done"
    final = [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)][-1]
    assert final.stage == Stage.FINAL


async def test_a_cap_that_trips_mid_round_settles_and_finishes(tmp_path: Path) -> None:
    run = LiveRun(tmp_path, costly_reply, cap=2.0)
    events = await run.events()
    calls_at_done = run.calls
    assert events[-1].event.type == "run.done"
    found = errors(events)
    assert [(e.code, e.recoverable) for e in found] == [("cost_cap_reached", True)]
    last = [e.event for e in events if isinstance(e.event, SlotStatusChanged)][-1]
    assert all(s.status != SlotStatus.RESEARCHING for s in last.slots)
    final = [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)][-1]
    assert final.stage == Stage.FINAL
    saved = run.kb.load_spec("run_0000000000c1")
    assert saved.input_hash == final.spec_hash
    assert all(s.status != SlotStatus.RESEARCHING for s in saved.slots)
    await asyncio.sleep(0.05)
    assert run.calls == calls_at_done
    assert [t for t in asyncio.all_tasks() if t is not asyncio.current_task()] == []


def agent_details(events: list[RunEvent], prefix: str) -> list[str]:
    return [
        e.event.detail
        for e in events
        if isinstance(e.event, AgentStatus)
        and e.event.agent_id.startswith(prefix)
        and e.event.state == AgentState.DONE
    ]


async def test_agents_stop_on_marginal_gain(tmp_path: Path) -> None:
    run = LiveRun(tmp_path, research_reply)
    events = await run.events()
    details = agent_details(events, "link_researcher:1")
    assert details
    assert all(d == "Done (no new lead in the last three tool calls)" for d in details)


async def test_agents_stop_at_their_deadline(tmp_path: Path) -> None:
    async def slow(system: str, payload: Json) -> httpx2.Response:
        if system.startswith("You are a link researcher"):
            run.clock.advance(61.0)
        return await research_reply(system, payload)

    run = LiveRun(tmp_path, slow)
    events = await run.events()
    details = agent_details(events, "link_researcher:1")
    assert details
    assert all(d == "Done (deadline reached)" for d in details)


async def test_the_round_deadline_is_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(research_round_module, "DEADLINE_GRACE_S", 0.05)

    async def late(system: str, payload: Json) -> httpx2.Response:
        if system.startswith("You plan research"):
            run.clock.advance(95.0)
        elif not system.startswith("You turn a what-if"):
            await asyncio.sleep(1.0)
        return await research_reply(system, payload)

    run = LiveRun(tmp_path, late)
    events = await run.events()
    codes = [(e.code, e.recoverable) for e in errors(events)]
    assert ("round_deadline", True) in codes
    assert events[-1].event.type == "run.done"
    saved = run.kb.load_spec("run_0000000000c1")
    assert all(s.status != SlotStatus.RESEARCHING for s in saved.slots)


async def test_a_failing_structurer_falls_back_to_the_offline_parser(tmp_path: Path) -> None:
    async def broken(system: str, payload: Json) -> httpx2.Response:
        if system.startswith("You turn a what-if"):
            return httpx2.Response(500, json={"type": "error", "error": {"type": "api_error"}})
        return answer(EMPTY_PLAN)

    events = await LiveRun(tmp_path, broken).events()
    assert [(e.code, e.recoverable) for e in errors(events)] == [("structurer_failed", True)]
    parsed = next(e.event for e in events if isinstance(e.event, ShockParsed))
    assert parsed.shock.target_id == "nvda"
    assert parsed.shock.shock_id.startswith("shk_")
    assert events[-1].event.type == "run.done"


async def test_closing_the_stream_cancels_and_awaits_the_run(
    tmp_path: Path, offline_settings: Settings
) -> None:
    orchestrator = create_orchestrator(
        research_kb(),
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(tmp_path),
        offline_settings,
        clock=FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: False,
    )
    stream = orchestrator.run(RunRequest(run_id="run_0000000000c4", question=NVDA_QUESTION))
    assert isinstance(stream, AsyncGenerator)
    first = await anext(stream)
    assert first.event.type == "run.started"
    await stream.aclose()
    current = asyncio.current_task()
    pending = [t for t in asyncio.all_tasks() if t is not current and "pipeline" in repr(t)]
    assert pending == []
