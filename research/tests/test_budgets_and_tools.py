import json
from pathlib import Path

import pytest

from ripple_contracts.enums import ShockClass, SourceTier
from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.models import Document, FilingHit
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.budget import AgentBudget, AgentLimits, RunBudget
from ripple_research.errors import UrlNotAllowedError
from ripple_research.state.documents import DocumentStore
from ripple_research.state.queries import QueryLedger, query_key
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import FakeClock

LIMITS = AgentLimits(max_tool_calls=3, deadline_s=60.0, max_output_tokens=1000, cost_budget_usd=0.5)


def test_agent_budget_stop_reasons(clock: FakeClock) -> None:
    tools = AgentBudget(LIMITS, clock)
    for _ in range(2):
        tools.record_tool(new_lead=True)
    assert tools.stop_reason() is None
    tools.record_tool(new_lead=True)
    assert tools.stop_reason() == "tool-call cap reached"
    deadline = AgentBudget(LIMITS, clock)
    clock.advance(59.0)
    assert deadline.stop_reason() is None
    clock.advance(1.0)
    assert deadline.stop_reason() == "deadline reached"
    leads = AgentBudget(AgentLimits(8, 60.0, 1000, 0.5), clock)
    for lead in (True, False, False):
        leads.record_tool(lead)
    assert leads.stop_reason() is None
    leads.record_tool(False)
    assert leads.stop_reason() == "no new lead in the last three tool calls"
    tokens = AgentBudget(LIMITS, clock)
    tokens.record_turn(1000, 0.0)
    assert tokens.stop_reason() == "output-token cap reached"
    cost = AgentBudget(LIMITS, clock)
    cost.record_turn(10, 0.5)
    assert cost.stop_reason() == "agent cost budget reached"


def test_run_budget_cap() -> None:
    budget = RunBudget(1.0)
    budget.charge(0.4)
    budget.check()
    with pytest.raises(BudgetExceeded, match="cost cap"):
        budget.charge(0.7)
    assert budget.exhausted


def test_run_output_token_cap_is_separate_from_cost() -> None:
    budget = RunBudget(100.0, max_output_tokens=1000)
    budget.charge(0.01, 600)
    assert budget.output_tokens == 600
    with pytest.raises(BudgetExceeded, match="output-token cap"):
        budget.charge(0.01, 400)
    assert budget.exhausted


ANET_URL = "https://www.sec.gov/Archives/edgar/data/1596532/anet.htm"


def make_tools(
    tmp_path: Path, names: list[str], ledger: QueryLedger | None = None
) -> ResearchTools:
    (tmp_path / "anet.txt").write_text(
        "Arista Networks annual report\nSales to Microsoft represented 20% of revenue. " + "x" * 50,
        "utf-8",
    )
    kb = InMemoryKB()
    filings = FakeFilingSource(tmp_path, {ANET_URL: "anet.txt"})
    return ResearchTools(names, filings, kb, DocumentStore(filings, kb), ledger or QueryLedger())


async def test_query_ledger_runs_each_search_once(tmp_path: Path) -> None:
    ledger = QueryLedger()
    tools = make_tools(tmp_path, ["edgar_search"], ledger)
    first = await tools.execute(
        "edgar_search", {"query": "Microsoft  revenue", "forms": ["10-K"], "company": "Arista"}
    )
    second = await tools.execute(
        "edgar_search", {"query": "revenue microsoft", "forms": ["10-k"], "company": "arista"}
    )
    assert first.text == second.text
    assert first.new_lead
    assert not second.new_lead
    assert query_key("A  b", ["10-K"], "X") == query_key("b a", ["10-k "], "x")
    calls: list[int] = []

    async def search() -> list[FilingHit]:
        calls.append(1)
        return []

    await ledger.search("k", search)
    _, cached = await ledger.search("k", search)
    assert cached
    assert calls == [1]


async def test_fetch_kb_and_event_tools(tmp_path: Path) -> None:
    tools = make_tools(tmp_path, ["edgar_fetch", "kb_lookup", "event_db_query"])
    fetched = await tools.execute("edgar_fetch", {"url": ANET_URL, "find": "Microsoft"})
    assert "Microsoft represented 20%" in json.loads(fetched.text)["passages"][0]
    again = await tools.execute("edgar_fetch", {"url": ANET_URL, "find": "x"})
    assert not again.new_lead
    lookup = await tools.execute(
        "kb_lookup", {"entity": "Microsoft", "counterparty": "Arista Networks"}
    )
    assert any(row["edge_id"] == "msft>anet:supplier" for row in json.loads(lookup.text))
    events = await tools.execute(
        "event_db_query", {"shock_class": ShockClass.KEY_PERSON_DEPARTURE.value}
    )
    rows = json.loads(events.text)
    assert rows
    assert {"company", "yf_symbol", "event_date"} == set(rows[0])
    assert (await tools.execute("edgar_search", {})).is_error
    assert (await tools.execute("edgar_fetch", {"url": 3})).is_error
    missing = await tools.execute(
        "edgar_fetch", {"url": "https://www.sec.gov/Archives/missing.htm", "find": "y"}
    )
    assert missing.is_error
    assert [s.name for s in tools.specs()] == ["edgar_fetch", "kb_lookup", "event_db_query"]


@pytest.mark.parametrize(
    "url",
    [
        "http://www.sec.gov/Archives/x.htm",
        "https://evil.example.com/x.htm",
        "https://www.sec.gov.evil.example/x.htm",
        "https://user@www.sec.gov/x.htm",
        "https://www.sec.gov:8443/x.htm",
        "file:///etc/passwd",
    ],
)
async def test_fetch_rejects_urls_outside_the_allow_list(tmp_path: Path, url: str) -> None:
    tools = make_tools(tmp_path, ["edgar_fetch"])
    outcome = await tools.execute("edgar_fetch", {"url": url, "find": "x"})
    assert outcome.is_error
    assert "not an allowed source" in outcome.text


class Redirecting(FakeFilingSource):
    async def fetch(self, url: str) -> tuple[Document, str]:
        document, text = await super().fetch(url)
        return document.model_copy(update={"url": "https://evil.example.com/landing"}), text


async def test_a_redirect_off_the_allow_list_is_refused(tmp_path: Path) -> None:
    (tmp_path / "anet.txt").write_text("Arista Networks annual report", "utf-8")
    kb = InMemoryKB()
    store = DocumentStore(Redirecting(tmp_path, {ANET_URL: "anet.txt"}), kb)
    with pytest.raises(UrlNotAllowedError):
        await store.fetch(ANET_URL)


async def test_company_site_fetch_gets_its_tier(tmp_path: Path) -> None:
    (tmp_path / "ir.txt").write_text("Arista Networks press release", "utf-8")
    url = "https://investors.arista.com/news/release.htm"
    kb = InMemoryKB()
    document, _ = await DocumentStore(FakeFilingSource(tmp_path, {url: "ir.txt"}), kb).fetch(url)
    assert document.tier == SourceTier.COMPANY_IR
