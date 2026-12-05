import asyncio
from collections.abc import Awaitable, Callable

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage

from ripple_contracts.errors import BudgetExceeded
from ripple_research.backends.budget import RunBudget, micro_usd
from ripple_research.backends.charging import Retry, reserved_call, retryable
from ripple_research.backends.live import LiveBackend
from ripple_research.backends.pricing import (
    HAIKU_LONG,
    PRICES,
    SEARCH_RESULT_TOKENS,
    call_ceiling_usd,
    search_contexts,
)
from ripple_research.errors import AgentFailedError, CallOverBudgetError
from ripple_research.roles import HAIKU, OPUS, SONNET
from ripple_testing.research import FakeClock

REQUEST = httpx2.Request("POST", "https://x.test")
CAP = 5.0
TASKS = 300
MODULUS = 2**64
type Send = Callable[[], Awaitable[BetaMessage]]


class Steps:
    def __init__(self, seed: int) -> None:
        self.state = seed + 1

    def random(self) -> float:
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % MODULUS
        return self.state / MODULUS

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * self.random()


def status(code: int) -> anthropic.APIStatusError:
    return anthropic.APIStatusError("x", response=httpx2.Response(code, request=REQUEST), body=None)


def message() -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": HAIKU,
            "content": [],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    )


def failing(*errors: BaseException) -> Send:
    pending = list(errors)

    async def send() -> BetaMessage:
        if pending:
            raise pending.pop(0)
        return message()

    return send


async def test_settled_reservations_leave_no_floating_point_remainder() -> None:
    budget = RunBudget(1.0)
    for amount in (0.1, 0.2, 0.3):
        await budget.reserve(amount)
    for amount in (0.1, 0.2, 0.3):
        await budget.settle(amount)
    assert (budget.reserved_usd, budget.outstanding) == (0.0, 0)
    await asyncio.wait_for(budget.reserve(0.5), 1.0)
    assert budget.reserved_usd == pytest.approx(0.5)
    assert micro_usd(0.1) == 100_000
    assert micro_usd(-1.0) == 0


async def test_spent_reservations_fail_fast_instead_of_waiting() -> None:
    budget = RunBudget(1.0)
    for amount in (0.1, 0.2, 0.3):
        await budget.reserve(amount)
    for amount in (0.1, 0.2, 0.3):
        await budget.settle(amount, amount)
    with pytest.raises(CallOverBudgetError):
        await asyncio.wait_for(budget.reserve(0.5), 1.0)


async def test_an_error_response_is_released_at_no_cost() -> None:
    budget = RunBudget(1.0)
    with pytest.raises(AgentFailedError):
        await reserved_call(failing(status(400)), budget, 0.4, "k")
    assert (budget.spent_usd, budget.reserved_usd, budget.outstanding) == (0.0, 0.0, 0)


@pytest.mark.parametrize(
    "error",
    [anthropic.APITimeoutError(request=REQUEST), TimeoutError(), RuntimeError("boom")],
)
async def test_a_call_that_may_have_been_sent_is_charged_its_ceiling(error: Exception) -> None:
    budget = RunBudget(1.0)
    with pytest.raises((AgentFailedError, TimeoutError, RuntimeError)):
        await reserved_call(failing(error), budget, 0.4, "k")
    assert budget.spent_usd == pytest.approx(0.4)
    assert budget.reserved_usd == 0.0


async def test_each_retry_reserves_and_is_charged_on_its_own() -> None:
    budget = RunBudget(5.0)
    errors = (status(529), anthropic.APIConnectionError(request=REQUEST))
    found = await reserved_call(failing(*errors), budget, 0.4, "k", Retry(3, 0.0))
    assert found.id == "m"
    assert budget.spent_usd == pytest.approx(0.4)
    assert budget.reserved_usd == pytest.approx(0.4)
    assert budget.outstanding == 1
    with pytest.raises(AgentFailedError):
        await reserved_call(failing(status(500), status(500)), budget, 0.4, "k", Retry(2, 0.0))
    with pytest.raises(AgentFailedError):
        await reserved_call(failing(status(400), status(400)), budget, 0.4, "k", Retry(3, 0.0))
    assert budget.spent_usd == pytest.approx(0.4)
    assert not retryable(status(401))
    assert retryable(status(429))
    await reserved_call(failing(), None, 0.4, "k")


def test_the_backend_does_its_own_retries_and_turns_the_sdk_retries_off() -> None:
    client = anthropic.AsyncAnthropic(api_key="test-key", max_retries=2)
    backend = LiveBackend(client, FakeClock())
    assert backend._retry == Retry(attempts=3)
    assert backend._client.max_retries == 0


def test_search_turns_reread_a_growing_context_for_every_model_in_the_chain() -> None:
    contexts = search_contexts(1_000, 100, 3)
    assert contexts == [1_000, *(1_100 + i * SEARCH_RESULT_TOKENS for i in (1, 2, 3))]
    one = sum(contexts) * PRICES[SONNET].cache_write_usd + 100 * PRICES[SONNET].output_usd
    assert call_ceiling_usd(2_000, 100, 3, [SONNET]) == pytest.approx(one / 1e6 + 0.03)
    declined = sum(contexts) * PRICES[SONNET].cache_write_usd / 1e6 + 0.03
    both = call_ceiling_usd(2_000, 100, 3, [OPUS, SONNET])
    assert both == pytest.approx(call_ceiling_usd(2_000, 100, 3, [OPUS]) + declined)
    late = search_contexts(95_000, 0, 1)
    priced = 95_000 * PRICES[HAIKU].cache_write_usd + late[1] * HAIKU_LONG.cache_write_usd
    assert call_ceiling_usd(190_000, 0, 1, [HAIKU]) == pytest.approx(priced / 1e6 + 0.01)


async def _spend(budget: RunBudget, rng: Steps, real: list[float], fails: float) -> None:
    ceiling = rng.uniform(0.2, 0.45) if rng.random() < 0.1 else rng.uniform(0.005, 0.03)
    actual = ceiling * rng.uniform(0.05, 1.0)
    fail = rng.random() < fails

    async def send() -> BetaMessage:
        await asyncio.sleep(rng.uniform(0, 0.005))
        real.append(actual)
        await asyncio.sleep(0)
        if fail:
            raise anthropic.APITimeoutError(request=REQUEST)
        return message()

    try:
        await reserved_call(send, budget, ceiling, "k")
        await budget.settle(ceiling, actual, 10)
    except (BudgetExceeded, AgentFailedError):
        pass


async def _stress(seed: int, cancels: float, fails: float) -> tuple[RunBudget, float, int]:
    rng = Steps(seed)
    budget = RunBudget(CAP)
    real: list[float] = []
    tasks = [asyncio.create_task(_spend(budget, rng, real, fails)) for _ in range(TASKS)]
    while any(not t.done() for t in tasks):
        await asyncio.sleep(0.001)
        for task in tasks:
            if not task.done() and rng.random() < cancels:
                task.cancel()
    _, pending = await asyncio.wait(tasks, timeout=5)
    return budget, sum(real), len(pending)


@pytest.mark.parametrize(("cancels", "fails"), [(0.0, 0.0), (0.02, 0.0), (0.0, 0.15), (0.05, 0.1)])
@pytest.mark.parametrize("seed", [0, 1, 2])
async def test_cancels_and_timeouts_never_let_real_spend_pass_the_cap(
    seed: int, cancels: float, fails: float
) -> None:
    budget, real, pending = await _stress(seed, cancels, fails)
    assert pending == 0
    assert real <= CAP
    assert real <= budget.spent_usd + 1e-9
    assert (budget.reserved_usd, budget.outstanding) == (0.0, 0)
