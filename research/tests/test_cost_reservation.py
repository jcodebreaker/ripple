import asyncio
import json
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
from ripple_research.backends.charging import Retry, reserved_call
from ripple_research.backends.fixtures import load_manifest
from ripple_research.backends.pricing import (
    HAIKU_LONG,
    PRICES,
    SEARCH_RESULT_TOKENS,
    TokenUsage,
    call_ceiling_usd,
    cost_usd,
    reachable_models,
)
from ripple_research.errors import AgentFailedError, CallOverBudgetError
from ripple_research.roles import EXTRACTION_CONCURRENCY, HAIKU, OPUS, SONNET
from ripple_testing import FakeFilingSource
from ripple_testing.research import FIXTURES, NVDA_QUESTION, FakeClock, research_kb

type Json = dict[str, object]
EXTRACTOR_PROMPT_CHARS = 15_000
HAIKU_CALL = TokenUsage(input_tokens=4_000, output_tokens=1_500)
DOCS = 20
PLAN = load_manifest(FIXTURES / "nvda_ceo_departure").calls[0].output
SHOCK: Json = {
    "shock_class": "key_person_departure",
    "target_name": "NVIDIA",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": [],
}


def test_ceilings_add_up_every_reachable_model() -> None:
    assert reachable_models(HAIKU, None) == [HAIKU]
    assert reachable_models(SONNET, "default") == sorted({OPUS, SONNET})
    assert reachable_models("mystery", None) == sorted(PRICES)
    haiku = call_ceiling_usd(EXTRACTOR_PROMPT_CHARS, 16_000, 0, [HAIKU])
    assert haiku == pytest.approx((7_500 * 0.125 + 16_000 * 0.5) / 1e6)
    chain = reachable_models(SONNET, "default")
    assert call_ceiling_usd(0, 1_000_000, 0, chain) == pytest.approx(PRICES[OPUS].output_usd)
    read = PRICES[OPUS].cache_write_usd + PRICES[SONNET].cache_write_usd
    assert call_ceiling_usd(2_000_000, 0, 0, chain) == pytest.approx(read)
    long = call_ceiling_usd(400_000, 0, 0, [HAIKU])
    assert long == pytest.approx(200_000 * HAIKU_LONG.cache_write_usd / 1e6)
    searched = 6 * SEARCH_RESULT_TOKENS * PRICES[HAIKU].cache_write_usd / 1e6
    assert call_ceiling_usd(0, 0, 3, [HAIKU]) == pytest.approx(searched + 0.03)


async def test_a_reservation_waits_for_headroom_and_never_deadlocks() -> None:
    budget = RunBudget(1.0)
    await budget.reserve(0.6)
    waiting = asyncio.create_task(budget.reserve(0.5))
    await asyncio.sleep(0)
    assert not waiting.done()
    await budget.settle(0.6, 0.3)
    await asyncio.wait_for(waiting, 1.0)
    assert budget.reserved_usd == pytest.approx(0.5)
    assert budget.spent_usd == pytest.approx(0.3)


async def test_a_call_that_can_never_fit_fails_fast() -> None:
    budget = RunBudget(1.0)
    budget.charge(0.6)
    with pytest.raises(CallOverBudgetError):
        await budget.reserve(0.5)
    await budget.reserve(0.3)
    waiting = asyncio.create_task(budget.reserve(0.5))
    await asyncio.sleep(0)
    await budget.settle(0.3, 0.1)
    with pytest.raises(CallOverBudgetError):
        await asyncio.wait_for(waiting, 1.0)
    assert budget.reserved_usd == 0.0


async def test_many_haiku_calls_fit_under_the_cap_after_three_dollars_of_spend() -> None:
    budget = RunBudget(5.0)
    budget.charge(3.0)
    ceiling = call_ceiling_usd(EXTRACTOR_PROMPT_CHARS, 16_000, 0, [HAIKU])
    gate = asyncio.Semaphore(EXTRACTION_CONCURRENCY)

    async def call() -> None:
        async with gate:
            await budget.reserve(ceiling)
            await asyncio.sleep(0)
            await budget.settle(ceiling, cost_usd(HAIKU, HAIKU_CALL), HAIKU_CALL.output_tokens)

    await asyncio.wait_for(asyncio.gather(*(call() for _ in range(200))), 5.0)
    assert budget.spent_usd < 5.0
    assert budget.reserved_usd == pytest.approx(0.0)


async def test_a_failed_or_cancelled_call_is_charged_its_ceiling() -> None:
    budget = RunBudget(1.0)

    async def broken() -> BetaMessage:
        raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x.test"))

    with pytest.raises(AgentFailedError):
        await reserved_call(broken, budget, 0.4, "extractor:1:x:0")
    assert budget.reserved_usd == 0.0
    assert budget.spent_usd == pytest.approx(0.4)
    started = asyncio.Event()

    async def slow() -> BetaMessage:
        started.set()
        await asyncio.sleep(10)
        raise AssertionError

    quick = Retry(grace_s=0.01)
    task = asyncio.create_task(reserved_call(slow, budget, 0.4, "extractor:1:y:0", quick))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert budget.reserved_usd == 0.0
    assert budget.spent_usd == pytest.approx(0.8)


def reply(payload: Json, content: object, tokens: tuple[int, int]) -> httpx2.Response:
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
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]},
        },
    )


def urls() -> list[str]:
    return [f"https://www.sec.gov/Archives/edgar/data/1045810/{i}/doc.htm" for i in range(DOCS)]


class Spender:
    def __init__(self) -> None:
        self.extractions = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        system = str(payload["system"][0]["text"])
        await asyncio.sleep(0)
        if system.startswith("You turn a what-if"):
            return reply(payload, SHOCK, (1_000, 100))
        if system.startswith("You plan research"):
            first = "Round: 1" in str(payload["messages"])
            return reply(payload, PLAN if first else {"assignments": []}, (400_000, 100))
        if system.startswith("You extract"):
            self.extractions += 1
            return reply(payload, {"claims": []}, (4_000, 1_500))
        if system.startswith("You are a link researcher"):
            leads = [
                {
                    "slot_id": "edge:nvda>tsmc:supplier:exists",
                    "url": u,
                    "section_hint": "",
                    "reason": "r",
                }
                for u in urls()
            ]
            return reply(payload, {"leads": leads}, (200_000, 100))
        empty: Json = {"events": []} if "analogue" in system else {"rows": []}
        return reply(payload, empty, (1_000, 100))


async def test_a_run_with_many_haiku_extractions_finishes_research_under_the_cap(
    tmp_path: Path,
) -> None:
    files = {url: f"doc{i}.txt" for i, url in enumerate(urls())}
    for url, name in files.items():
        (tmp_path / name).write_text(f"NVIDIA annual report {url}. TSMC makes our chips.")
    spender = Spender()

    def client() -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(spender)
        return anthropic.AsyncAnthropic(
            api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
        )

    orchestrator = create_orchestrator(
        research_kb(),
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(tmp_path, files),
        Settings(research_mode="live", replay_speed=0.0, v0_runs=100, final_runs=200),
        clock=FakeClock(),
        credentials=lambda: True,
        client_factory=client,
    )
    request = RunRequest(run_id="run_0000000000d1", question=NVDA_QUESTION)
    events = [e async for e in orchestrator.run(request)]
    done = events[-1].event
    assert isinstance(done, RunDone)
    assert [e.event.code for e in events if isinstance(e.event, RunError)] == []
    assert spender.extractions == DOCS
    assert 3.0 < done.cost_usd < 5.0
