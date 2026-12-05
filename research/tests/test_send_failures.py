import asyncio
import json
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.models import RunDone, RunError, RunRequest
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.backends.budget import RunBudget
from ripple_research.backends.charging import (
    MAX_RETRY_WAIT_S,
    Retry,
    never_sent,
    reserved_call,
    retry_delay,
)
from ripple_research.backends.fixtures import load_manifest
from ripple_research.backends.live import LiveBackend
from ripple_research.errors import AgentFailedError, CallOverBudgetError
from ripple_research.roles import HAIKU
from ripple_testing import FakeFilingSource
from ripple_testing.research import FIXTURES, NVDA_QUESTION, FakeClock, research_kb

type Handler = Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]]
type Json = dict[str, object]
REQUEST = httpx2.Request("POST", "https://x.test")
PLAN = load_manifest(FIXTURES / "nvda_ceo_departure").calls[0].output
SHOCK: Json = {
    "shock_class": "key_person_departure",
    "target_name": "NVIDIA",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": [],
}


def ok(payload: Json, content: object) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": payload["model"],
            "content": [{"type": "text", "text": json.dumps(content)}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1_000, "output_tokens": 100},
        },
    )


def client(handler: Handler) -> anthropic.AsyncAnthropic:
    transport = httpx2.MockTransport(handler)
    return anthropic.AsyncAnthropic(
        api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
    )


class Raising:
    def __init__(self, *errors: type[httpx2.TransportError]) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)("boom", request=request)
        return ok(json.loads(request.content), {})


def sender(handler: Handler) -> Callable[[], Awaitable[BetaMessage]]:
    api = client(handler)

    async def send() -> BetaMessage:
        return await api.beta.messages.create(
            model=HAIKU, max_tokens=10, messages=[{"role": "user", "content": "hi"}]
        )

    return send


@pytest.mark.parametrize("error", [httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout])
async def test_a_request_that_never_left_is_released_at_zero(
    error: type[httpx2.TransportError],
) -> None:
    budget = RunBudget(1.0)
    handler = Raising(error, error, error)
    with pytest.raises(AgentFailedError):
        await reserved_call(sender(handler), budget, 0.4, "k", Retry(attempts=3, delay_s=0.0))
    assert handler.calls == 3
    assert (budget.spent_usd, budget.measured_usd, budget.reserved_usd) == (0.0, 0.0, 0.0)
    assert budget.outstanding == 0


async def test_a_read_timeout_after_sending_keeps_the_conservative_charge() -> None:
    budget = RunBudget(1.0)
    handler = Raising(httpx2.ReadTimeout)
    message = await reserved_call(sender(handler), budget, 0.4, "k", Retry(attempts=2, delay_s=0.0))
    assert message.usage.output_tokens == 100
    assert budget.spent_usd == pytest.approx(0.4)
    assert budget.measured_usd == 0.0


def test_only_transport_causes_that_never_sent_count_as_unsent() -> None:
    bare = anthropic.APIConnectionError(request=REQUEST)
    assert not never_sent(bare)
    assert not never_sent(RuntimeError("x"))
    caused = anthropic.APITimeoutError(request=REQUEST)
    caused.__cause__ = httpx2.ReadTimeout("slow", request=REQUEST)
    assert not never_sent(caused)
    caused.__cause__ = httpx2.ConnectTimeout("slow", request=REQUEST)
    assert never_sent(caused)


def limited(headers: dict[str, str]) -> anthropic.APIStatusError:
    response = httpx2.Response(429, headers=headers, request=REQUEST)
    return anthropic.APIStatusError("x", response=response, body=None)


def test_a_rate_limit_waits_as_long_as_the_server_asks() -> None:
    retry = Retry(attempts=4, delay_s=0.5)
    assert retry_delay(limited({}), retry, 1) == 0.5
    assert retry_delay(limited({}), retry, 3) == 2.0
    assert retry_delay(limited({"retry-after": "3"}), retry, 1) == 3.0
    assert retry_delay(limited({"retry-after-ms": "2500"}), retry, 1) == 2.5
    assert retry_delay(limited({"retry-after-ms": "100"}), retry, 1) == 0.5
    assert retry_delay(limited({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}), retry, 1) == 0.5
    assert retry_delay(limited({"retry-after": "600"}), retry, 1) == MAX_RETRY_WAIT_S
    assert retry_delay(anthropic.APIConnectionError(request=REQUEST), retry, 2) == 1.0


async def test_a_rate_limited_call_retries_after_the_header() -> None:
    seen: list[str] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.path)
        if len(seen) == 1:
            return httpx2.Response(429, headers={"retry-after-ms": "1"}, json={"type": "error"})
        return ok(json.loads(request.content), {})

    budget = RunBudget(1.0)
    await reserved_call(sender(handler), budget, 0.4, "k", Retry(attempts=2, delay_s=0.0))
    assert len(seen) == 2
    assert budget.spent_usd == budget.measured_usd


async def test_one_backend_attempt_is_one_http_request() -> None:
    seen: list[str] = []

    async def overloaded(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.path)
        return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})

    api = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(overloaded)),
        max_retries=2,
    )
    backend = LiveBackend(api, FakeClock())
    with pytest.raises(anthropic.APIStatusError):
        await backend._client.beta.messages.create(
            model=HAIKU, max_tokens=10, messages=[{"role": "user", "content": "hi"}]
        )
    assert len(seen) == 1


async def test_budget_waiters_are_served_first_in_first_out() -> None:
    budget = RunBudget(1.0)
    for _ in range(3):
        await budget.reserve(0.3)
    big = asyncio.create_task(budget.reserve(0.5))
    await asyncio.sleep(0)
    small = asyncio.create_task(budget.reserve(0.05))
    await asyncio.sleep(0)
    assert (big.done(), small.done(), budget.waiting) == (False, False, 2)
    budget.release(0.3, 0.05)
    await asyncio.sleep(0)
    assert not big.done()
    budget.release(0.3, 0.05)
    await asyncio.wait_for(big, 1.0)
    await asyncio.wait_for(small, 1.0)
    assert budget.reserved_usd == pytest.approx(0.85)
    assert budget.waiting == 0


async def test_a_cancelled_waiter_hands_its_turn_on() -> None:
    budget = RunBudget(1.0)
    await budget.reserve(0.6)
    big = asyncio.create_task(budget.reserve(0.5))
    await asyncio.sleep(0)
    small = asyncio.create_task(budget.reserve(0.1))
    await asyncio.sleep(0)
    big.cancel()
    await asyncio.wait_for(small, 1.0)
    assert big.cancelled()
    assert budget.reserved_usd == pytest.approx(0.7)


async def test_a_call_that_can_never_fit_fails_without_waiting() -> None:
    budget = RunBudget(1.0)
    budget.charge(0.6)
    await budget.reserve(0.1)
    with pytest.raises(CallOverBudgetError):
        await asyncio.wait_for(budget.reserve(0.5), 1.0)
    assert (budget.outstanding, budget.waiting) == (1, 0)


async def test_run_done_reports_measured_cost_not_the_held_ceiling(tmp_path: Path) -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        system = str(payload["system"][0]["text"])
        if system.startswith("You are a player profiler"):
            raise httpx2.ReadTimeout("slow", request=request)
        if system.startswith("You turn a what-if"):
            return ok(payload, SHOCK)
        if system.startswith("You plan research"):
            return ok(payload, PLAN if "Round: 1" in str(payload["messages"]) else {})
        return ok(payload, {"events": []} if "analogue" in system else {"leads": []})

    orchestrator = create_orchestrator(
        research_kb(),
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(tmp_path),
        Settings(research_mode="live", replay_speed=0.0, v0_runs=100, final_runs=200),
        clock=FakeClock(),
        credentials=lambda: True,
        client_factory=lambda: client(handler),
    )
    request = RunRequest(run_id="run_0000000000d2", question=NVDA_QUESTION)
    events = [e async for e in orchestrator.run(request)]
    done = events[-1].event
    assert isinstance(done, RunDone)
    assert "agent_failed" in [e.event.code for e in events if isinstance(e.event, RunError)]
    assert 0.0 < done.cost_usd < 0.1
