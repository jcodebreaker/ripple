import asyncio
import json

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage, BetaMessageParam

from ripple_contracts.enums import AgentRole, AgentState
from ripple_research.backends.base import CallRequest, ToolOutcome, ToolSpec
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.backends.charging import Retry, reserved_call
from ripple_research.backends.live import LiveBackend, drop_paused_turns
from ripple_research.roles import HAIKU, REQUEST_MAX_TOKENS, SONNET
from ripple_research.schemas import LeadBatch
from ripple_testing.research import FakeClock

type Json = dict[str, object]
REQUEST = httpx2.Request("POST", "https://x.test")
GRACE = Retry(grace_s=1.0)


def body(content: list[Json], stop: str, tokens: int = 1_000) -> Json:
    return {
        "id": "m",
        "type": "message",
        "role": "assistant",
        "model": SONNET,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": tokens, "output_tokens": 100},
    }


def message() -> BetaMessage:
    return BetaMessage.model_validate(body([], "end_turn"))


def priced(sent: BetaMessage) -> tuple[float, int]:
    return 0.05, sent.usage.output_tokens


async def cancelled_mid_send(
    finish: asyncio.Event, retry: Retry, outcome: BaseException | None = None, late: bool = False
) -> RunBudget:
    budget = RunBudget(1.0)
    started = asyncio.Event()

    async def send() -> BetaMessage:
        started.set()
        await finish.wait()
        if outcome is not None:
            raise outcome
        return message()

    task = asyncio.create_task(reserved_call(send, budget, 0.4, "k", retry, priced))
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    if not late:
        finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (budget.reserved_usd, budget.outstanding) == (0.0, 0)
    return budget


async def test_a_cancelled_call_that_finishes_within_the_grace_is_settled_from_usage() -> None:
    budget = await cancelled_mid_send(asyncio.Event(), GRACE)
    assert (budget.spent_usd, budget.measured_usd) == (0.05, 0.05)


async def test_a_cancelled_call_that_ends_in_an_error_response_costs_nothing() -> None:
    error = anthropic.APIStatusError("x", response=httpx2.Response(500, request=REQUEST), body=None)
    budget = await cancelled_mid_send(asyncio.Event(), GRACE, error)
    assert budget.spent_usd == 0.0


async def test_a_cancelled_call_past_the_grace_keeps_the_conservative_charge() -> None:
    budget = await cancelled_mid_send(asyncio.Event(), Retry(grace_s=0.01), late=True)
    assert (budget.spent_usd, budget.measured_usd) == (0.4, 0.0)


async def test_a_late_call_without_a_price_is_held() -> None:
    budget = RunBudget(1.0)

    async def send() -> BetaMessage:
        await asyncio.sleep(0.01)
        return message()

    task = asyncio.create_task(reserved_call(send, budget, 0.4, "k", GRACE))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert budget.spent_usd == 0.4


async def test_a_second_cancel_during_the_grace_holds_and_drains_the_call() -> None:
    budget = RunBudget(1.0)
    started = asyncio.Event()

    async def send() -> BetaMessage:
        started.set()
        await asyncio.sleep(10)
        return message()

    task = asyncio.create_task(reserved_call(send, budget, 0.4, "k", Retry(grace_s=10.0)))
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1.0)
    assert budget.spent_usd == 0.4
    current = asyncio.current_task()
    assert [t for t in asyncio.all_tasks() if t is not current] == []


async def test_a_deadline_lets_the_in_flight_call_settle_from_usage() -> None:
    budget = RunBudget(1.0)

    async def send() -> BetaMessage:
        await asyncio.sleep(0.05)
        return message()

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await reserved_call(send, budget, 0.4, "k", GRACE, priced)
    assert budget.spent_usd == 0.05


def test_the_backend_grace_is_configurable() -> None:
    client = anthropic.AsyncAnthropic(api_key="test-key", max_retries=0)
    assert LiveBackend(client, FakeClock(), settle_grace_s=2.5)._retry.grace_s == 2.5


def test_paused_turns_are_dropped_back_to_the_last_user_message() -> None:
    first: BetaMessageParam = {"role": "user", "content": "u"}
    paused: BetaMessageParam = {"role": "assistant", "content": "p"}
    messages = [first, paused, paused]
    drop_paused_turns(messages)
    assert messages == [first]
    alone = [paused]
    drop_paused_turns(alone)
    assert alone == [paused]


async def ignore(state: AgentState, detail: str) -> None:
    return None


class OneTool:
    def specs(self) -> list[ToolSpec]:
        return [ToolSpec("kb_lookup", "Look up.", LeadBatch)]

    async def execute(self, name: str, arguments: dict[str, object]) -> ToolOutcome:
        return ToolOutcome("[]", False)


async def test_a_forced_final_answer_after_a_pause_never_resends_the_paused_turn() -> None:
    bodies: list[Json] = []
    answer: Json = {"type": "text", "text": json.dumps({"leads": []})}
    paused: Json = {"type": "text", "text": "p" * 100_000}
    replies = [
        body([paused], "pause_turn", 150_000),
        body([answer], "end_turn"),
        body([answer], "end_turn"),
    ]

    async def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=replies[len(bodies) - 1])

    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    request = CallRequest(
        key="analogue_researcher:1:0",
        role=AgentRole.ANALOGUE_RESEARCHER,
        model=SONNET,
        effort="medium",
        system="s",
        user="u",
        output_type=LeadBatch,
        limits=AgentLimits(8, 60.0, 4000, 1.0),
        max_tokens=REQUEST_MAX_TOKENS,
        tools=OneTool(),
        run_budget=RunBudget(0.75),
    )
    result = await LiveBackend(client, FakeClock()).call(request, ignore)
    assert result.stop_reason == "the cost cap cannot cover another tool turn"
    forced = bodies[1]
    assert forced["tool_choice"] == {"type": "none"}
    assert forced["messages"] == [{"role": "user", "content": "u"}]
    assert HAIKU not in json.dumps(forced)
