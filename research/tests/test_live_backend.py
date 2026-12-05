import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from ripple_contracts.enums import AgentRole, AgentState
from ripple_contracts.errors import BudgetExceeded
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.base import CallRequest
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.backends.live import LiveBackend
from ripple_research.errors import AgentFailedError, AgentRefusedError, AgentTruncatedError
from ripple_research.roles import HAIKU, OPUS, REQUEST_MAX_TOKENS, SONNET
from ripple_research.schemas import ExtractedClaims, LeadBatch, Plan
from ripple_research.state.documents import DocumentStore
from ripple_research.state.queries import QueryLedger
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import FakeClock

type Json = dict[str, object]
FORBIDDEN = ("temperature", "top_p", "top_k", "budget_tokens")
PLAN = {"assignments": [{"agent_role": "link_researcher", "slot_ids": ["s"], "guidance": "g"}]}


def path(value: object, *keys: str | int) -> object:
    for key in keys:
        if isinstance(key, str):
            assert isinstance(value, dict)
            value = value[key]
        else:
            assert isinstance(value, list)
            value = value[key]
    return value


def message(
    content: list[Json], stop: str = "end_turn", output: int = 50, model: str = "s"
) -> Json:
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 1000,
            "output_tokens": output,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }


def text(payload: object) -> Json:
    return {"type": "text", "text": json.dumps(payload)}


def tool_use(name: str, arguments: Json, ident: str = "toolu_1") -> Json:
    return {"type": "tool_use", "id": ident, "name": name, "input": arguments}


class Stub:
    def __init__(self, responses: list[tuple[int, Json]]) -> None:
        self.responses = list(responses)
        self.bodies: list[Json] = []
        self.betas: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.betas.append(request.headers.get("anthropic-beta", ""))
        status, body = self.responses.pop(0)
        return httpx2.Response(status, json=body)


def stub_client(stub: Stub) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(stub)),
        max_retries=0,
    )


def backend(stub: Stub, clock: FakeClock) -> LiveBackend:
    return LiveBackend(stub_client(stub), clock, "run_stub")


async def ignore(state: AgentState, detail: str) -> None:
    return None


def limits(tools: int = 8) -> AgentLimits:
    return AgentLimits(tools, 60.0, 4000, 1.0)


def plan_request(model: str = OPUS, budget: RunBudget | None = None) -> CallRequest[Plan]:
    return CallRequest(
        key="planner:1:0",
        role=AgentRole.PLANNER,
        model=model,
        effort="high",
        system="sys",
        user="report",
        output_type=Plan,
        limits=limits(0),
        max_tokens=REQUEST_MAX_TOKENS,
        run_budget=budget,
    )


async def test_request_construction(clock: FakeClock) -> None:
    stub = Stub([(200, message([text(PLAN)]))])
    budget = RunBudget(5.0)
    result = await backend(stub, clock).call(plan_request(budget=budget), ignore)
    body = stub.bodies[0]
    assert body["model"] == OPUS
    assert body["thinking"] == {"type": "adaptive"}
    config = body["output_config"]
    assert isinstance(config, dict)
    assert config["effort"] == "high"
    assert config["format"]["type"] == "json_schema"
    assert "assignments" in config["format"]["schema"]["properties"]
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in stub.betas[0]
    assert body["max_tokens"] == REQUEST_MAX_TOKENS
    assert body["system"] == [{"type": "text", "text": "sys"}]
    assert "tools" not in body
    assert "tool_choice" not in body
    assert not any(f'"{name}"' in json.dumps(body) for name in FORBIDDEN)
    assert result.output == Plan.model_validate(PLAN)
    assert result.model == OPUS
    assert result.cost_usd == pytest.approx(1000 * 4 / 1e6 + 50 * 20 / 1e6)
    assert budget.spent_usd == pytest.approx(result.cost_usd)


async def test_haiku_has_no_fallback(clock: FakeClock) -> None:
    stub = Stub([(200, message([text({"claims": []})]))])
    request = CallRequest(
        key="extractor:1:abc:0",
        role=AgentRole.EXTRACTOR,
        model=HAIKU,
        effort="low",
        system="s",
        user="u",
        output_type=ExtractedClaims,
        limits=limits(0),
        max_tokens=REQUEST_MAX_TOKENS,
    )
    await backend(stub, clock).call(request, ignore)
    assert "fallbacks" not in stub.bodies[0]
    assert "server-side-fallback" not in stub.betas[0]
    assert path(stub.bodies[0], "output_config", "effort") == "low"


FILING_URL = "https://www.sec.gov/Archives/edgar/data/1596532/filing.htm"


def link_request(tmp_path: Path, tools: int = 8, search: bool = False) -> CallRequest[LeadBatch]:
    (tmp_path / "filing.txt").write_text(
        "Arista Networks annual report. Microsoft represented 20%.", "utf-8"
    )
    kb, filings = InMemoryKB(), FakeFilingSource(tmp_path, {FILING_URL: "filing.txt"})
    names = ["edgar_search", "edgar_fetch", "kb_lookup"]
    executor = ResearchTools(names, filings, kb, DocumentStore(filings, kb), QueryLedger())
    return CallRequest(
        key="link_researcher:1:0",
        role=AgentRole.LINK_RESEARCHER,
        model=SONNET,
        effort="medium",
        system="s",
        user="u",
        output_type=LeadBatch,
        limits=limits(tools),
        max_tokens=REQUEST_MAX_TOKENS,
        tools=executor,
        web_search=search,
    )


async def test_tool_loop(tmp_path: Path, clock: FakeClock) -> None:
    search = tool_use(
        "edgar_search", {"query": "Microsoft", "forms": ["10-K"], "company": "Arista"}
    )
    stub = Stub(
        [
            (200, message([search], "tool_use")),
            (200, message([text({"leads": []})])),
        ]
    )
    states: list[AgentState] = []

    async def progress(state: AgentState, detail: str) -> None:
        states.append(state)

    result = await backend(stub, clock).call(link_request(tmp_path), progress)
    first, second = stub.bodies
    tools = first["tools"]
    assert isinstance(tools, list)
    assert all(t.get("strict") is True for t in tools if "input_schema" in t)
    assert first["tool_choice"] == {"type": "auto"}
    results = path(second, "messages", -1, "content")
    assert path(results, 0, "type") == "tool_result"
    assert "filing.htm" in str(path(results, 0, "content"))
    assert result.searches == 1
    assert states == [AgentState.SEARCHING]


async def test_tool_cap_forces_a_final_answer(tmp_path: Path, clock: FakeClock) -> None:
    fetch = tool_use("edgar_fetch", {"url": FILING_URL, "find": "Microsoft"})
    lookup = tool_use("kb_lookup", {"entity": "Microsoft", "counterparty": "Arista"}, "toolu_2")
    stub = Stub(
        [
            (200, message([fetch], "tool_use")),
            (200, message([lookup], "tool_use")),
            (200, message([text({"leads": []})])),
        ]
    )
    result = await backend(stub, clock).call(link_request(tmp_path, tools=1), ignore)
    assert stub.bodies[1]["tool_choice"] == {"type": "none"}
    assert path(stub.bodies[2], "messages", -1, "content", 0, "is_error") is True
    assert result.stop_reason == "tool-call cap reached"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        ((200, message([], "refusal")), AgentRefusedError),
        ((200, message([text(PLAN)], "max_tokens")), AgentTruncatedError),
        ((200, message([{"type": "text", "text": "not json"}])), AgentFailedError),
        (
            (500, {"type": "error", "error": {"type": "api_error", "message": "boom"}}),
            AgentFailedError,
        ),
    ],
)
async def test_typed_failures(
    clock: FakeClock, response: tuple[int, Json], error: type[Exception]
) -> None:
    with pytest.raises(error):
        await backend(Stub([response]), clock).call(plan_request(), ignore)


async def test_pause_turn_continues(clock: FakeClock) -> None:
    stub = Stub([(200, message([], "pause_turn")), (200, message([text(PLAN)]))])
    result = await backend(stub, clock).call(plan_request(), ignore)
    assert len(stub.bodies) == 2
    assert result.output.assignments[0].guidance == "g"


async def test_run_budget_blocks_the_call(clock: FakeClock) -> None:
    stub = Stub([(200, message([text(PLAN)]))])
    with pytest.raises(BudgetExceeded):
        await backend(stub, clock).call(plan_request(budget=RunBudget(0.0)), ignore)
    assert stub.bodies == []


async def test_web_search_turns_are_structured_by_a_separate_call(
    tmp_path: Path, clock: FakeClock
) -> None:
    notes: Json = {"type": "text", "text": "Found a filing about Arista and Microsoft."}
    stub = Stub([(200, message([notes])), (200, message([text({"leads": []})]))])
    result = await backend(stub, clock).call(link_request(tmp_path, search=True), ignore)
    search, structuring = stub.bodies
    assert "format" not in str(path(search, "output_config"))
    assert '"type": "web_search_20260209"' in json.dumps(path(search, "tools"))
    assert path(structuring, "output_config", "format", "type") == "json_schema"
    assert "tools" not in structuring
    assert "tool_choice" not in structuring
    assert path(structuring, "messages", 0, "role") == "user"
    assert "assistant" not in json.dumps(path(structuring, "messages"))
    assert "Found a filing about Arista" in str(path(structuring, "messages", 0, "content"))
    assert result.output == LeadBatch(leads=[])


def iteration(kind: str, model: str, output: int) -> Json:
    cache = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return {"type": kind, "model": model, "input_tokens": 1000, "output_tokens": output, **cache}


async def test_cost_follows_iterations_and_the_serving_model(clock: FakeClock) -> None:
    served = message([text(PLAN)], model=SONNET)
    parts = [iteration("message", OPUS, 10), iteration("fallback_message", SONNET, 40)]
    served["usage"] = {"input_tokens": 1, "output_tokens": 1, "iterations": parts}
    budget = RunBudget(5.0)
    result = await backend(Stub([(200, served)]), clock).call(plan_request(budget=budget), ignore)
    opus = (1000 * 4 + 10 * 20) / 1e6
    sonnet = (1000 * 2 + 40 * 10) / 1e6
    assert result.cost_usd == pytest.approx(opus + sonnet)
    assert result.model == SONNET
    assert budget.output_tokens == 50
    plain = message([text(PLAN)], model=SONNET)
    second = await backend(Stub([(200, plain)]), clock).call(plan_request(), ignore)
    assert second.cost_usd == pytest.approx((1000 * 2 + 50 * 10) / 1e6)
