import json
from pathlib import Path

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessageParam, BetaToolResultBlockParam

from ripple_contracts.enums import AgentRole, AgentState
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.base import CallRequest
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.backends.live import LiveBackend
from ripple_research.backends.pricing import priced_model
from ripple_research.backends.request import (
    MAX_SOURCE_URLS,
    seen_urls,
    structuring_messages,
)
from ripple_research.roles import HAIKU, OPUS, REQUEST_MAX_TOKENS, SONNET
from ripple_research.schemas import LeadBatch
from ripple_research.state.documents import DocumentStore
from ripple_research.state.queries import QueryLedger
from ripple_research.text.windows import WINDOW_CHARS, extraction_windows
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import FakeClock, research_kb

type Json = dict[str, object]
FILING_URL = "https://www.sec.gov/Archives/edgar/data/1596532/filing.htm"
ENTITIES = {e.entity_id: e for e in research_kb().list_entities()}


@pytest.mark.parametrize(
    ("served", "requested", "priced"),
    [
        (SONNET, OPUS, SONNET),
        (None, SONNET, SONNET),
        ("claude-opus-9-1", HAIKU, OPUS),
        ("claude-haiku-9-1", HAIKU, HAIKU),
        ("claude-sonnet-9-1", HAIKU, SONNET),
        ("mystery-model", HAIKU, OPUS),
    ],
)
def test_unknown_models_are_priced_at_their_dearest_known_rate(
    served: str | None, requested: str, priced: str
) -> None:
    assert priced_model(served, requested) == priced


def test_structuring_gets_the_urls_seen_in_tool_results() -> None:
    many = " ".join(f"https://www.sec.gov/{i}.htm" for i in range(MAX_SOURCE_URLS + 5))
    result: BetaToolResultBlockParam = {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": many + ".",
    }
    messages: list[BetaMessageParam] = [
        {"role": "user", "content": "brief https://ignored.example/x"},
        {"role": "user", "content": [result]},
    ]
    urls = seen_urls(messages)
    assert len(urls) == MAX_SOURCE_URLS
    assert urls[0] == "https://www.sec.gov/0.htm"
    assert "https://ignored.example/x" not in urls
    text = str(structuring_messages("u", "notes", urls[:1])[0]["content"])
    assert "notes" in text
    assert "https://www.sec.gov/0.htm" in text
    assert "Sources" not in str(structuring_messages("u", "notes", [])[0]["content"])


class Stub:
    def __init__(self, responses: list[Json]) -> None:
        self.responses = list(responses)
        self.bodies: list[Json] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=self.responses.pop(0))


def message(content: list[Json], stop: str = "end_turn") -> Json:
    usage = {"input_tokens": 100, "output_tokens": 10}
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": SONNET,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {**usage, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
    }


async def ignore(state: AgentState, detail: str) -> None:
    return None


async def test_a_web_search_answer_is_structured_with_the_fetched_urls(tmp_path: Path) -> None:
    (tmp_path / "filing.txt").write_text("Arista Networks report. Microsoft is a customer.")
    kb, filings = InMemoryKB(), FakeFilingSource(tmp_path, {FILING_URL: "filing.txt"})
    tools = ResearchTools(["edgar_fetch"], filings, kb, DocumentStore(filings, kb), QueryLedger())
    fetch: Json = {
        "type": "tool_use",
        "id": "t1",
        "name": "edgar_fetch",
        "input": {"url": FILING_URL},
    }
    notes: Json = {"type": "text", "text": "Arista names Microsoft."}
    answer: Json = {"type": "text", "text": json.dumps({"leads": []})}
    stub = Stub([message([fetch], "tool_use"), message([notes]), message([answer])])
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(stub)),
        max_retries=0,
    )
    request = CallRequest(
        key="link_researcher:1:0",
        role=AgentRole.LINK_RESEARCHER,
        model=SONNET,
        effort="medium",
        system="s",
        user="u",
        output_type=LeadBatch,
        limits=AgentLimits(8, 60.0, 4000, 1.0),
        max_tokens=REQUEST_MAX_TOKENS,
        tools=tools,
        web_search=True,
        run_budget=RunBudget(5.0),
    )
    result = await LiveBackend(client, FakeClock()).call(request, ignore)
    assert result.output == LeadBatch(leads=[])
    assert FILING_URL in json.dumps(stub.bodies[-1]["messages"])
    assert request.run_budget is not None
    assert request.run_budget.reserved_usd == 0.0


def test_hints_and_figures_rank_before_plain_mentions() -> None:
    msft, anet = ENTITIES["msft"], ENTITIES["anet"]
    filler = "Arista Networks designs switches. " * 400
    text = (
        "Microsoft agreement. Microsoft risk. "
        + filler
        + "Microsoft is a partner. "
        + filler
        + "Sales to Microsoft represented 19% of total revenue. "
        + filler
    )
    hinted = extraction_windows(text, [msft, anet], {"anet"}, ["Sales to Microsoft represented"])
    assert "19%" in hinted[0]
    plain = extraction_windows(text, [msft, anet], {"anet"})
    assert "19%" in plain[0]
    assert all(len(w) <= WINDOW_CHARS for w in plain)


def test_without_a_known_filer_the_most_named_company_is_presumed_filer() -> None:
    nvda, tsmc = ENTITIES["nvda"], ENTITIES["tsmc"]
    sections = [f"NVIDIA Corporation section {i}. " + "lorem ipsum " * 90 for i in range(40)]
    sections[30] += "We use foundries, such as TSMC, to make our wafers. "
    windows = extraction_windows("".join(sections), [nvda, tsmc], set())
    assert any("TSMC" in w for w in windows)
