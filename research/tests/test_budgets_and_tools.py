import json
from pathlib import Path

import anthropic
import pytest

from ripple_contracts.enums import AgentRole, ShockClass, SourceTier
from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.models import Document, FilingHit, SlotStatusChanged
from ripple_research.agents.extract import WindowCounter, group_leads
from ripple_research.agents.tools import ResearchTools, windows_around
from ripple_research.backends.budget import AgentBudget, AgentLimits, RunBudget
from ripple_research.backends.live import LiveBackend
from ripple_research.backends.pricing import TokenUsage, cost_usd, priced_model
from ripple_research.errors import UrlNotAllowedError
from ripple_research.roles import HAIKU, OPUS, ROLE_TABLE
from ripple_research.schemas import Lead
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_research.state.queries import QueryLedger, query_key
from ripple_research.text.windows import WINDOW_CHARS, extraction_windows
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import FakeClock

LIMITS = AgentLimits(max_tool_calls=3, deadline_s=60.0, max_output_tokens=1000, cost_budget_usd=0.5)


def test_agent_stops_at_tool_cap(clock: FakeClock) -> None:
    budget = AgentBudget(LIMITS, clock)
    for _ in range(2):
        budget.record_tool(new_lead=True)
        assert budget.stop_reason() is None
    budget.record_tool(new_lead=True)
    assert budget.stop_reason() == "tool-call cap reached"


def test_agent_stops_at_deadline(clock: FakeClock) -> None:
    budget = AgentBudget(LIMITS, clock)
    clock.advance(59.0)
    assert budget.stop_reason() is None
    clock.advance(1.0)
    assert budget.stop_reason() == "deadline reached"


def test_agent_stops_without_new_leads(clock: FakeClock) -> None:
    budget = AgentBudget(AgentLimits(8, 60.0, 1000, 0.5), clock)
    for lead in (True, False, False):
        budget.record_tool(lead)
    assert budget.stop_reason() is None
    budget.record_tool(False)
    assert budget.stop_reason() == "no new lead in the last three tool calls"


def test_agent_output_and_cost_caps(clock: FakeClock) -> None:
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


def test_pricing() -> None:
    usage = TokenUsage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=0,
        cache_write_tokens=0,
        web_searches=2,
    )
    assert cost_usd(OPUS, usage) == pytest.approx(24.02)
    long = TokenUsage(
        input_tokens=200_000,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        web_searches=0,
    )
    assert cost_usd(HAIKU, long) == pytest.approx(0.1)
    assert usage.plus(usage).web_searches == 4
    assert priced_model(HAIKU, OPUS) == HAIKU
    assert priced_model("stub", OPUS) == OPUS
    assert priced_model(None, OPUS) == OPUS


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


async def test_query_ledger_duplicate_hits_cache_and_counts(tmp_path: Path) -> None:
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


async def test_ledger_runs_search_once() -> None:
    ledger = QueryLedger()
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
    assert len(json.loads(events.text)) == 6
    assert (await tools.execute("edgar_search", {})).is_error
    assert (await tools.execute("edgar_fetch", {"url": 3})).is_error
    missing = await tools.execute(
        "edgar_fetch", {"url": "https://www.sec.gov/Archives/missing.htm", "find": "y"}
    )
    assert missing.is_error
    assert [s.name for s in tools.specs()] == ["edgar_fetch", "kb_lookup", "event_db_query"]


def test_windows_around() -> None:
    text = "a" * 5000 + "needle" + "b" * 5000 + "needle" + "c" * 100
    windows = windows_around(text, "needle")
    assert len(windows) == 2
    assert all("needle" in w for w in windows)
    assert windows_around("short text", "absent") == ["short text"]


def test_extraction_windows_and_leads() -> None:
    kb = InMemoryKB()
    msft = kb.get_entity("msft")
    text = "filler " * 3000 + "Microsoft buys switches. " + "filler " * 3000
    windows = extraction_windows(text, [msft], set())
    assert len(windows) == 1
    assert len(windows[0]) <= WINDOW_CHARS
    assert "Microsoft" in windows[0]
    assert extraction_windows("short", [msft], set()) == ["short"]
    assert extraction_windows("z" * 20000, [msft], set()) == ["z" * WINDOW_CHARS]
    leads = [
        Lead(slot_id="a", url="u1", section_hint="Customers", reason=""),
        Lead(slot_id="b", url="u1", section_hint="", reason=""),
        Lead(slot_id="a", url="u1", section_hint="Customers", reason=""),
        Lead(slot_id="c", url="u2", section_hint="", reason=""),
    ]
    jobs = group_leads(leads)
    assert [(j.url, j.slot_ids, j.hints) for j in jobs] == [
        ("u1", ("a", "b"), ("Customers",)),
        ("u2", ("c",), ()),
    ]
    counter = WindowCounter(1)
    assert counter.take()
    assert not counter.take()


def test_windows_rank_a_late_counterparty_first() -> None:
    kb = InMemoryKB()
    nvda, tsmc = kb.get_entity("nvda"), kb.get_entity("tsmc")
    filler = "lorem ipsum dolor sit amet " * 40
    parts = []
    for index in range(40):
        parts.append(f"NVIDIA Corporation section {index}. " + filler)
        if index == 30:
            parts.append(
                "We utilize foundries, such as TSMC, to produce our semiconductor wafers. "
            )
    text = "".join(parts)
    assert len(text) > 44_000
    assert text.find("TSMC") > 30_000
    windows = extraction_windows(text, [nvda, tsmc], {"nvda"})
    assert any("such as TSMC" in w for w in windows)
    assert "such as TSMC" in windows[0]


def test_windows_use_section_hints_before_filer_mentions() -> None:
    kb = InMemoryKB()
    nvda = kb.get_entity("nvda")
    text = "NVIDIA overview. " + "y" * 30_000 + " Concentration of Revenue section. " + "z" * 30_000
    windows = extraction_windows(text, [nvda], {"nvda"}, ["Concentration of Revenue"])
    assert "Concentration of Revenue" in windows[0]
    assert "NVIDIA overview" in windows[1]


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


async def test_backend_closes_its_client(clock: FakeClock) -> None:
    client = anthropic.AsyncAnthropic(api_key="test-key", max_retries=0)
    await LiveBackend(client, clock).aclose()
    assert client.is_closed()


def test_roles_send_large_request_max_tokens() -> None:
    for role in (AgentRole.PLANNER, AgentRole.LINK_RESEARCHER):
        assert ROLE_TABLE[role].max_tokens >= 16_000
    assert all(c.max_output_tokens >= c.max_tokens for c in ROLE_TABLE.values())


def test_event_log_ignores_emits_after_close() -> None:
    log = EventLog("run_0000000000c5", FakeClock())
    assert log.emit(EMPTY_SLOTS) is not None
    log.close()
    log.close()
    assert log.emit(EMPTY_SLOTS) is None
    assert log.emit(EMPTY_SLOTS) is None


EMPTY_SLOTS = SlotStatusChanged(slots=[])
