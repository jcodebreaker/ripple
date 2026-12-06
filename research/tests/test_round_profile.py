import asyncio
import math
from dataclasses import dataclass, replace

import pytest
from pydantic import BaseModel

from ripple_contracts.enums import AgentRole
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.budget import RunBudget
from ripple_research.backends.pricing import (
    CHARS_PER_TOKEN,
    TokenUsage,
    call_ceiling_usd,
    cost_usd,
    reachable_models,
)
from ripple_research.backends.replay import ReplayBackend
from ripple_research.backends.request import create_args, first_message, prompt_chars
from ripple_research.roles import EXTRACTION_CONCURRENCY
from ripple_testing.research import MSFT_QUESTION, Runner

CAP = 5.0
TOOL_WINDOW_CHARS = 6_000
SEARCH_TOKENS_SEEN = 6_000
OUTPUT_TOKENS = 2_000
TOOL_TURNS = 4
SEARCH_TURNS = 3
LATENCY_S = 0.002
SEARCHES_PER_AGENT = 3
SEARCHING_ROLES = frozenset({AgentRole.ANALOGUE_RESEARCHER, AgentRole.LINK_RESEARCHER})


@dataclass(frozen=True)
class Call:
    key: str
    model: str
    prompt_chars: int
    max_tokens: int
    searches: int
    models: tuple[str, ...]
    tools: bool


async def recorded_round_one(run_question: Runner, monkeypatch: pytest.MonkeyPatch) -> list[Call]:
    calls: list[Call] = []
    original = ReplayBackend.call

    async def record[T: BaseModel](
        self: ReplayBackend, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        args = create_args(request, allow_tools=True)
        searching = request.role in SEARCHING_ROLES
        searches = SEARCHES_PER_AGENT if searching else 0
        models = tuple(reachable_models(args.model, args.fallbacks))
        chars = prompt_chars(args, first_message(request.user))
        tools = request.tools is not None
        calls.append(Call(request.key, args.model, chars, args.max_tokens, searches, models, tools))
        return await original(self, request, progress)

    monkeypatch.setattr(ReplayBackend, "call", record)
    await run_question(MSFT_QUESTION)
    return [c for c in calls if c.key.split(":")[1] == "1"]


def turns(call: Call) -> int:
    if call.searches:
        return SEARCH_TURNS
    return TOOL_TURNS if call.tools else 1


async def one_turn(budget: RunBudget, call: Call, chars: int, peak: list[int]) -> int:
    ceiling = call_ceiling_usd(chars, call.max_tokens, call.searches, call.models)
    await budget.reserve(ceiling)
    peak.append(budget.waiting)
    await asyncio.sleep(LATENCY_S)
    seen = call.searches * SEARCH_TOKENS_SEEN
    usage = TokenUsage(
        input_tokens=math.ceil(chars / CHARS_PER_TOKEN) + seen,
        output_tokens=OUTPUT_TOKENS,
        web_searches=call.searches,
    )
    cost = cost_usd(call.model, usage)
    assert cost <= ceiling
    budget.release(ceiling, cost, OUTPUT_TOKENS)
    budget.check()
    return seen * CHARS_PER_TOKEN + TOOL_WINDOW_CHARS


async def agent(budget: RunBudget, call: Call, gate: asyncio.Semaphore, peak: list[int]) -> None:
    async with gate:
        chars = call.prompt_chars
        for _ in range(turns(call)):
            chars += await one_turn(budget, call, chars, peak)
        if call.searches:
            await one_turn(budget, replace(call, searches=0), chars, peak)


async def test_a_realistic_msft_round_one_fits_under_the_cap_with_queueing(
    run_question: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = await recorded_round_one(run_question, monkeypatch)
    assert {c.key.split(":")[0] for c in calls} >= {"planner", "link_researcher", "extractor"}
    assert any(c.searches for c in calls)
    budget = RunBudget(CAP)
    peak: list[int] = []
    planner = [c for c in calls if c.key.startswith("planner")]
    rest = [c for c in calls if not c.key.startswith("planner")]
    free = asyncio.Semaphore(len(rest))
    await agent(budget, planner[0], free, peak)
    extract = asyncio.Semaphore(EXTRACTION_CONCURRENCY)
    gates = [extract if c.key.startswith("extractor") else free for c in rest]
    await asyncio.gather(*(agent(budget, c, g, peak) for c, g in zip(rest, gates, strict=True)))
    assert 0.0 < budget.measured_usd < CAP
    assert budget.spent_usd == budget.measured_usd
    assert (budget.outstanding, budget.reserved_usd, budget.waiting) == (0, 0.0, 0)
    assert max(peak) >= 1
