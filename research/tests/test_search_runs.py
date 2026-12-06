import json
from datetime import date
from pathlib import Path

import anthropic
import httpx2
import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import AgentState
from ripple_contracts.models import AgentStatus, RunDone, RunRequest
from ripple_contracts.search import SearchHit
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.budget import RunBudget
from ripple_research.backends.fixtures import load_manifest
from ripple_research.errors import CallOverBudgetError
from ripple_research.search.agent_search import AgentSearch, SearchScope
from ripple_research.search.service import SearchService, choose_providers, provider_order
from ripple_research.state.documents import DocumentStore
from ripple_research.state.queries import QueryLedger
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.fake_search import FakeSearchProvider
from ripple_testing.research import FIXTURES, NVDA_QUESTION, FakeClock, research_kb

type Json = dict[str, object]
FILING = "https://www.sec.gov/Archives/edgar/data/1045810/ceo.htm"
HITS = [
    SearchHit(url=FILING, published_at=date(2024, 3, 1), excerpts=["CEO resigned"]),
    SearchHit(url="https://news.example.com/ceo", published_at=date(2024, 3, 1)),
    SearchHit(url="https://www.sec.gov/late.htm", published_at=date(2027, 1, 1)),
    SearchHit(url="https://www.sec.gov/undated.htm"),
]
SCOPE = SearchScope("Past CEO exits", ("sec.gov",), None, date(2026, 12, 1), True)


@pytest.fixture(autouse=True)
def _no_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PARALLEL_API_KEY", raising=False)


async def test_a_failed_primary_falls_back_once_and_both_attempts_are_charged() -> None:
    primary = FakeSearchProvider("parallel", fail=True, spent_on_failure_usd=0.002)
    fallback = FakeSearchProvider("anthropic", HITS, price_usd=0.04)
    budget = RunBudget(5.0)
    search = AgentSearch(SearchService([primary, fallback], budget), SCOPE, 3)
    outcome = await search.run(["nvidia ceo resigned " + "word " * 20])
    assert len(primary.requests) == len(fallback.requests) == 1
    assert len(fallback.requests[0].queries[0].split()) == 12
    assert fallback.requests[0].include_domains == ["sec.gov"]
    results = json.loads(outcome.text)["results"]
    assert [r["url"] for r in results] == [FILING]
    assert json.loads(outcome.text)["dropped"] == 3
    assert outcome.cost_usd == pytest.approx(0.042)
    assert budget.spent_usd == pytest.approx(0.042)
    assert (budget.reserved_usd, budget.outstanding) == (0.0, 0)


async def test_when_every_provider_fails_the_tool_reports_an_error_and_its_charge(
    tmp_path: Path,
) -> None:
    providers = [
        FakeSearchProvider("parallel", fail=True, spent_on_failure_usd=0.002),
        FakeSearchProvider("anthropic", fail=True, spent_on_failure_usd=0.03),
    ]
    budget = RunBudget(5.0)
    web = AgentSearch(SearchService(providers, budget), SCOPE, 3)
    kb, filings = InMemoryKB(), FakeFilingSource(tmp_path)
    store = DocumentStore(filings, kb)
    tools = ResearchTools(["web_search"], filings, kb, store, QueryLedger(), web)
    outcome = await tools.execute("web_search", {"queries": ["nvidia ceo resigned"]})
    assert outcome.is_error
    assert "search failed" in outcome.text
    assert outcome.cost_usd == pytest.approx(0.032)
    assert budget.measured_usd == pytest.approx(0.032)


async def test_the_cost_cap_blocks_a_search_it_cannot_cover() -> None:
    provider = FakeSearchProvider("parallel", HITS, price_usd=0.01)
    service = SearchService([provider], RunBudget(0.005))
    with pytest.raises(CallOverBudgetError):
        await AgentSearch(service, SCOPE, 3).run(["q"])
    assert provider.requests == []


async def test_the_per_agent_search_limit_holds() -> None:
    provider = FakeSearchProvider("parallel", HITS)
    search = AgentSearch(SearchService([provider], RunBudget(5.0)), SCOPE, 2)
    outcomes = [await search.run(["q"]) for _ in range(3)]
    assert [o.is_error for o in outcomes] == [False, False, True]
    assert len(provider.requests) == 2


@pytest.mark.parametrize(
    ("choice", "parallel", "anthropic_ok", "order"),
    [
        ("auto", True, True, ["parallel", "anthropic"]),
        ("auto", False, True, ["anthropic"]),
        ("auto", False, False, []),
        ("anthropic", True, True, ["anthropic", "parallel"]),
        ("parallel", True, False, ["parallel"]),
        ("off", True, True, []),
    ],
)
def test_provider_order(choice: str, parallel: bool, anthropic_ok: bool, order: list[str]) -> None:
    settings = Settings.model_validate({"search_provider": choice})
    assert provider_order(settings, parallel, anthropic_ok) == order


def test_auto_picks_parallel_only_when_its_key_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    def client() -> anthropic.AsyncAnthropic:
        return anthropic.AsyncAnthropic(api_key="test-key")

    assert [p.name for p in choose_providers(Settings(), lambda: True, client)] == ["anthropic"]
    monkeypatch.setenv("PARALLEL_API_KEY", "test-parallel-key")
    chosen = choose_providers(Settings(), lambda: True, client)
    assert [p.name for p in chosen] == ["parallel", "anthropic"]
    assert "test-parallel-key" not in repr(Settings())


SHOCK: Json = {
    "shock_class": "key_person_departure",
    "target_name": "NVIDIA",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": [],
}
PLAN = load_manifest(FIXTURES / "nvda_ceo_departure").calls[0].output
FINAL: dict[str, Json] = {
    "You are a link researcher": {"leads": []},
    "You are an analogue researcher": {"events": []},
    "You are a player profiler": {"rows": []},
}


def reply(content: list[Json], stop: str = "end_turn") -> httpx2.Response:
    message = {
        "id": "m",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 100},
    }
    return httpx2.Response(200, json=message)


def answer(payload: object) -> httpx2.Response:
    return reply([{"type": "text", "text": json.dumps(payload)}])


class ScriptedModel:
    def __init__(self) -> None:
        self.tool_results: list[str] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        system = payload["system"][0]["text"]
        messages = json.dumps(payload["messages"])
        if system.startswith("You turn a what-if"):
            return answer(SHOCK)
        if system.startswith("You plan research"):
            return answer(PLAN if "Round: 1" in messages else {"assignments": []})
        analogue = system.startswith("You are an analogue researcher")
        if analogue and "tool_result" not in messages:
            tool = {"type": "tool_use", "id": "toolu_1", "name": "web_search"}
            names = [t["name"] for t in payload.get("tools", [])]
            assert "web_search" in names
            return reply([{**tool, "input": {"queries": ["nvidia ceo resigned"]}}], "tool_use")
        if analogue:
            self.tool_results.append(messages)
        return answer(next(v for k, v in FINAL.items() if system.startswith(k)))

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(self.handle)
        http = httpx2.AsyncClient(transport=transport)
        return anthropic.AsyncAnthropic(api_key="test-key", http_client=http, max_retries=0)


async def test_a_live_run_searches_through_the_fallback_and_keeps_results_as_leads(
    tmp_path: Path,
) -> None:
    model = ScriptedModel()
    primary = FakeSearchProvider("parallel", fail=True)
    fallback = FakeSearchProvider("anthropic", HITS)
    settings = Settings(research_mode="live", replay_speed=0.0, v0_runs=100, final_runs=200)
    orchestrator = create_orchestrator(
        research_kb(),
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(tmp_path),
        settings,
        clock=FakeClock(),
        credentials=lambda: True,
        client_factory=model.client,
        search=lambda: [primary, fallback],
    )
    request = RunRequest(run_id="run_00000000005e", question=NVDA_QUESTION)
    events = [e.event async for e in orchestrator.run(request)]
    sent = fallback.requests[0]
    assert sent.include_domains[0] == "sec.gov"
    assert "nvidia.com" in sent.include_domains
    assert len(sent.include_domains) == len(set(sent.include_domains)) == 48
    assert NVDA_QUESTION not in sent.objective
    assert (sent.published_before, sent.strict_dates) == (date(2026, 12, 4), False)
    assert FILING in model.tool_results[0]
    assert "undated.htm" in model.tool_results[0]
    assert "late.htm" not in model.tool_results[0]
    assert "news.example.com" not in model.tool_results[0]
    assert "leads only" in model.tool_results[0]
    done = [
        e
        for e in events
        if isinstance(e, AgentStatus)
        and e.agent_id.startswith("analogue_researcher")
        and e.state == AgentState.DONE
    ]
    assert done[0].searches_used == 1
    assert done[0].cost_usd > fallback.price_usd
    final = events[-1]
    assert isinstance(final, RunDone)
    assert final.cost_usd > fallback.price_usd
    assert primary.closed
    assert fallback.closed
