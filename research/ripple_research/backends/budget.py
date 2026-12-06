import asyncio
import math
from collections import deque
from dataclasses import dataclass

from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.settings import Settings
from ripple_research.clock import Clock
from ripple_research.errors import CallOverBudgetError

MARGINAL_GAIN_WINDOW = 3
RUN_MAX_OUTPUT_TOKENS = 400_000
MICRO = 1_000_000


def micro_usd(amount: float) -> int:
    return max(0, math.ceil(round(amount * MICRO, 6)))


def judge_reserve_active(settings: Settings, active: bool) -> bool:
    reserve = settings.judge_reserve_usd
    return active and settings.judge_enabled and 0.0 < reserve < settings.cost_cap_usd


class RunBudget:
    def __init__(self, cap_usd: float, max_output_tokens: int = RUN_MAX_OUTPUT_TOKENS) -> None:
        self._cap = micro_usd(cap_usd)
        self._spent = 0
        self._measured = 0
        self._max_output_tokens = max_output_tokens
        self._output_tokens = 0
        self._reserved = 0
        self._outstanding = 0
        self._queue: deque[asyncio.Event] = deque()

    @property
    def cap_usd(self) -> float:
        return self._cap / MICRO

    @property
    def spent_usd(self) -> float:
        return self._spent / MICRO

    @property
    def measured_usd(self) -> float:
        return self._measured / MICRO

    @property
    def reserved_usd(self) -> float:
        return self._reserved / MICRO

    @property
    def outstanding(self) -> int:
        return self._outstanding

    @property
    def waiting(self) -> int:
        return len(self._queue)

    @property
    def output_tokens(self) -> int:
        return self._output_tokens

    @property
    def exhausted(self) -> bool:
        return self._spent >= self._cap or self._output_tokens >= self._max_output_tokens

    def check(self) -> None:
        if self._spent >= self._cap:
            raise BudgetExceeded(f"cost cap of ${self._cap / MICRO:.2f} reached")
        if self._output_tokens >= self._max_output_tokens:
            raise BudgetExceeded(f"run output-token cap of {self._max_output_tokens} reached")

    def _admit(self, need: int) -> bool:
        self.check()
        if self._spent + need > self._cap:
            raise CallOverBudgetError(
                f"the ${self._cap / MICRO:.2f} cost cap cannot cover this call's "
                f"${need / MICRO:.2f} ceiling"
            )
        if self._spent + self._reserved + need > self._cap:
            return False
        self._reserved += need
        self._outstanding += 1
        return True

    def _wake_head(self) -> None:
        if self._queue:
            self._queue[0].set()

    async def reserve(self, amount: float) -> None:
        need = micro_usd(amount)
        if not self._queue and self._admit(need):
            return
        turn = asyncio.Event()
        self._queue.append(turn)
        try:
            while self._queue[0] is not turn or not self._admit(need):
                await turn.wait()
                turn.clear()
        finally:
            self._queue.remove(turn)
            self._wake_head()

    def release(
        self, reserved: float, cost: float = 0.0, output_tokens: int = 0, held: float = 0.0
    ) -> None:
        self._outstanding = max(0, self._outstanding - 1)
        self._reserved = max(0, self._reserved - micro_usd(reserved)) if self._outstanding else 0
        self._spent += micro_usd(cost) + micro_usd(held)
        self._measured += micro_usd(cost)
        self._output_tokens += max(0, output_tokens)
        self._wake_head()

    async def settle(self, reserved: float, cost: float = 0.0, output_tokens: int = 0) -> None:
        self.release(reserved, cost, output_tokens)
        self.check()

    def charge(self, cost: float, output_tokens: int = 0) -> None:
        self._spent += micro_usd(cost)
        self._measured += micro_usd(cost)
        self._output_tokens += max(0, output_tokens)
        self.check()


@dataclass(frozen=True)
class AgentLimits:
    max_tool_calls: int
    deadline_s: float
    max_output_tokens: int
    cost_budget_usd: float


class AgentBudget:
    def __init__(self, limits: AgentLimits, clock: Clock) -> None:
        self._limits = limits
        self._clock = clock
        self._started = clock.monotonic()
        self._tool_calls = 0
        self._output_tokens = 0
        self._cost = 0.0
        self._recent: list[bool] = []

    def elapsed_s(self) -> float:
        return self._clock.monotonic() - self._started

    def record_tool(self, new_lead: bool) -> None:
        self._tool_calls += 1
        self._recent = [*self._recent, new_lead][-MARGINAL_GAIN_WINDOW:]

    def record_turn(self, output_tokens: int, cost: float) -> None:
        self._output_tokens += output_tokens
        self._cost += cost

    def stop_reason(self) -> str | None:
        if self._tool_calls >= self._limits.max_tool_calls:
            return "tool-call cap reached"
        if self.elapsed_s() >= self._limits.deadline_s:
            return "deadline reached"
        if self._output_tokens >= self._limits.max_output_tokens:
            return "output-token cap reached"
        if self._cost >= self._limits.cost_budget_usd:
            return "agent cost budget reached"
        if len(self._recent) == MARGINAL_GAIN_WINDOW and not any(self._recent):
            return "no new lead in the last three tool calls"
        return None
