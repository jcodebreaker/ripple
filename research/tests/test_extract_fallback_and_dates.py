from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel

from ripple_contracts.enums import AgentState, ResearchMode, SlotKind, SourceTier
from ripple_contracts.models import (
    AgentStatus,
    Document,
    EvidenceAdded,
    FilingMeta,
    RunError,
    RunRequest,
)
from ripple_contracts.search import ExtractedPage
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research.agents.analogue_check import PROVIDER_TEXT, add_analogues
from ripple_research.agents.common import evidence_quotes, tools_for
from ripple_research.agents.extract import DocumentJob, WindowCounter, extract_job
from ripple_research.agents.findings import AnalogueFindings
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.budget import RunBudget
from ripple_research.question.parse import parse_question
from ripple_research.question.shock import build_shock
from ripple_research.schemas import ProposedEvent
from ripple_research.search.service import SearchService
from ripple_research.slots.pools import edge_pools
from ripple_research.state.context import RunContext
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_research.verify.as_of import AFTER_AS_OF_CODE, AsOfCut
from ripple_research.verify.claims import Checked
from ripple_research.verify.sessions import NEW_YORK
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.fake_search import FakeSearchProvider
from ripple_testing.research import (
    MSFT_QUESTION,
    NVDA_QUESTION,
    FakeClock,
    make_viewer,
    research_kb_data,
)

RUN_DAY = date(2026, 12, 4)
PAST = date(2026, 6, 1)
IR_URL = "https://investors.arista.com/news/microsoft.htm"
FILING_URL = "https://www.sec.gov/Archives/edgar/data/1596532/anet-10k.htm"
SHELL = "<div id='root'></div> Arista Networks Investor Relations. Loading the news release"
CHALLENGE = "Just a moment... Checking your browser before accessing investors.arista.com"
EXISTS = "edge:msft>anet:supplier:exists"
EXPOSURE = "edge:msft>anet:supplier:exposure"
CUSTOMER = "Microsoft is a customer of Arista Networks"
RELEASE = (
    "Arista Networks press release. Microsoft is a customer of Arista Networks and buys its "
    "data centre switches. Microsoft accounted for 10% of Arista Networks revenue. "
    + "Arista Networks reported growth across its cloud titan customers. "
    * 12
)
EXTRACT_USD = 0.001
TSMC_CLAIM = "clm_f1eb577fb7c4eaf6"
type Answer = dict[str, object]


class ScriptedBackend:
    def __init__(self, answers: list[Answer]) -> None:
        self.answers = list(answers)

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        answer = self.answers.pop(0)
        return CallResult(output=request.output_type.model_validate(answer), model="m")

    async def aclose(self) -> None:
        return None


class DatedFilings(FakeFilingSource):
    def __init__(
        self, directory: Path, urls: dict[str, str], meta: dict[str, FilingMeta], dated: date | None
    ) -> None:
        super().__init__(directory, urls, meta)
        self.dated = dated

    async def fetch(self, url: str) -> tuple[Document, str]:
        document, text = await super().fetch(url)
        return document.model_copy(update={"published_at": self.dated}), text


def claim(slot_id: str, quote: str, value: float | None) -> Answer:
    return {
        "slot_id": slot_id,
        "quote": quote,
        "value": value,
        "unit": "fraction" if value is not None else "text",
        "period": "FY2025" if value is not None else None,
        "subject": "Microsoft",
        "object": "Arista Networks",
    }


def context_for(
    tmp_path: Path,
    texts: dict[str, str],
    *,
    as_of: date = RUN_DAY,
    providers: list[FakeSearchProvider] | None = None,
    answers: list[Answer] | None = None,
    meta: dict[str, FilingMeta] | None = None,
    dated: date | None = None,
    question: str = MSFT_QUESTION,
    cap_usd: float = 1.0,
) -> RunContext:
    names = {}
    for index, (url, text) in enumerate(texts.items()):
        names[url] = f"page{index}.txt"
        (tmp_path / names[url]).write_text(text, "utf-8")
    kb = InMemoryKB(research_kb_data())
    filings = DatedFilings(tmp_path, names, meta or {}, dated)
    clock = FakeClock()
    budget = RunBudget(cap_usd)
    search = SearchService(providers or [], budget)
    context = RunContext(
        request=RunRequest(run_id="run_0000000000fb", question=question),
        settings=Settings(),
        kb=kb,
        engine=create_engine(),
        viewer=make_viewer(),
        filings=filings,
        clock=clock,
        log=EventLog("run_0000000000fb", clock),
        mode=ResearchMode.LIVE,
        backend=ScriptedBackend(answers or []),
        budget=budget,
        documents=DocumentStore(filings, kb, search),
        search=search,
        opened_on=RUN_DAY,
    )
    parsed = parse_question(question, kb.list_entities())
    shock = build_shock("shk_fallback", question, parsed, as_of)
    context.spec = context.engine.build_spec(shock, kb, context.run_id)
    return context


def parallel(published: date | None = date(2026, 11, 2)) -> FakeSearchProvider:
    page = ExtractedPage(
        url=IR_URL, title="Arista and Microsoft", published_at=published, text=RELEASE
    )
    return FakeSearchProvider("parallel", pages=[page], extract_price_usd=EXTRACT_USD)


async def drained(context: RunContext) -> list[object]:
    context.log.close()
    return [e.event async for e in context.log.drain()]


def agent_costs(events: list[object]) -> float:
    return sum(
        e.cost_usd for e in events if isinstance(e, AgentStatus) and e.state == AgentState.DONE
    )


async def extract(context: RunContext, url: str, slots: tuple[str, ...]) -> list[Checked]:
    sink: list[Checked] = []
    await extract_job(context, 1, DocumentJob(url, slots, ()), WindowCounter(), sink)
    return sink


async def test_an_unreadable_company_page_is_read_once_by_the_provider_then_verified(
    tmp_path: Path,
) -> None:
    provider, other = parallel(), FakeSearchProvider("anthropic")
    exists = claim(EXISTS, CUSTOMER, None)
    valued = claim(EXPOSURE, "Microsoft accounted for 10% of Arista Networks revenue.", 0.10)
    context = context_for(
        tmp_path,
        {IR_URL: SHELL},
        providers=[provider, other],
        answers=[{"claims": [exists, valued]}],
    )
    checked = await extract(context, IR_URL, (EXISTS, EXPOSURE))
    again = await context.store().read(IR_URL)
    events = await drained(context)
    assert provider.extracted == [[IR_URL]]
    assert other.extracted == []
    assert again.cost_usd == 0.0
    assert context.budget.measured_usd == pytest.approx(EXTRACT_USD)
    assert (context.budget.reserved_usd, context.budget.outstanding) == (0.0, 0)
    verdicts = {c.slot_id: (c.accepted, c.reason) for c in checked}
    assert verdicts[EXISTS] == (True, None)
    assert verdicts[EXPOSURE][0] is False
    assert "filing" in (verdicts[EXPOSURE][1] or "")
    document = checked[0].evidence.document
    assert document.tier == SourceTier.COMPANY_IR
    assert document.url == IR_URL
    assert "parallel extract" in document.publisher
    assert document.published_at == date(2026, 11, 2)
    assert context.kb.document_text(document.doc_id) == RELEASE
    assert len([e for e in events if isinstance(e, EvidenceAdded)]) == 2
    assert agent_costs(events) == pytest.approx(context.budget.measured_usd)


async def test_agent_costs_add_up_when_a_paid_extract_turns_out_late(tmp_path: Path) -> None:
    provider = parallel(published=date(2026, 6, 20))
    context = context_for(tmp_path, {IR_URL: SHELL}, as_of=PAST, providers=[provider])
    assert await extract(context, IR_URL, (EXISTS,)) == []
    events = await drained(context)
    assert AFTER_AS_OF_CODE in [e.code for e in events if isinstance(e, RunError)]
    assert provider.extracted == [[IR_URL]]
    assert agent_costs(events) == pytest.approx(context.budget.measured_usd)
    assert context.budget.measured_usd == pytest.approx(EXTRACT_USD)


async def test_the_reading_agent_is_charged_for_a_fallback_through_its_tool(
    tmp_path: Path,
) -> None:
    provider = parallel()
    context = context_for(tmp_path, {IR_URL: SHELL}, providers=[provider])
    tools = tools_for(context, ["edgar_fetch"])
    first = await tools.execute("edgar_fetch", {"url": IR_URL, "find": "customer"})
    second = await tools.execute("edgar_fetch", {"url": IR_URL, "find": "customer"})
    assert first.cost_usd == pytest.approx(EXTRACT_USD)
    assert CUSTOMER in first.text
    assert second.cost_usd == 0.0
    assert provider.extracted == [[IR_URL]]


@pytest.mark.parametrize(
    ("url", "text", "extracting", "dated", "cap_usd"),
    [
        (FILING_URL, SHELL, True, None, 1.0),
        (IR_URL, RELEASE, True, None, 1.0),
        (IR_URL, SHELL, False, None, 1.0),
        (IR_URL, CHALLENGE, True, None, 1.0),
        (IR_URL, SHELL, True, date(2026, 6, 2), 1.0),
        (IR_URL, SHELL, True, None, EXTRACT_USD / 2),
    ],
)
async def test_no_fallback_for_filings_readable_or_challenge_pages_late_pages_or_no_budget(
    tmp_path: Path, url: str, text: str, extracting: bool, dated: date | None, cap_usd: float
) -> None:
    provider = parallel() if extracting else FakeSearchProvider("anthropic")
    context = context_for(
        tmp_path, {url: text}, as_of=PAST, providers=[provider], dated=dated, cap_usd=cap_usd
    )
    page = await context.store().read(url, as_of=PAST)
    assert page.text == text
    assert page.extracted_by is None
    assert provider.extracted == []
    assert context.budget.measured_usd == 0.0


def filing_meta(filed: date, accepted: datetime | None) -> FilingMeta:
    return FilingMeta(
        url=FILING_URL,
        form_type="10-K",
        document_type="10-K",
        registrant_cik="1596532",
        registrant_name="Arista Networks, Inc.",
        filed=filed,
        accepted_at=accepted,
    )


def new_york(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK)


@pytest.mark.parametrize(
    ("url", "as_of", "dated", "meta", "refused"),
    [
        (IR_URL, PAST, date(2026, 6, 2), None, True),
        (IR_URL, PAST, None, None, True),
        (IR_URL, RUN_DAY, None, None, False),
        (IR_URL, PAST, PAST, None, False),
        (FILING_URL, PAST, None, filing_meta(PAST, new_york(PAST, 17, 45)), True),
        (FILING_URL, PAST, None, filing_meta(PAST, new_york(PAST, 15, 30)), False),
        (FILING_URL, PAST, None, filing_meta(date(2026, 5, 29), None), False),
    ],
)
async def test_a_stored_page_dated_after_the_as_of_never_becomes_evidence(
    tmp_path: Path,
    url: str,
    as_of: date,
    dated: date | None,
    meta: FilingMeta | None,
    refused: bool,
) -> None:
    context = context_for(
        tmp_path,
        {url: RELEASE},
        as_of=as_of,
        answers=[{"claims": [claim(EXISTS, CUSTOMER, None)]}],
        meta={url: meta} if meta else None,
        dated=dated,
    )
    checked = await extract(context, url, (EXISTS,))
    codes = [e.code for e in await drained(context) if isinstance(e, RunError)]
    assert (checked == []) is refused
    assert (AFTER_AS_OF_CODE in codes) is refused
    backend = context.backend
    assert isinstance(backend, ScriptedBackend)
    assert len(backend.answers) == (1 if refused else 0)


def test_the_as_of_moment_is_the_new_york_close() -> None:
    cut = AsOfCut(PAST, strict=True)
    assert cut.admits_moment(PAST)
    assert cut.admits_moment(new_york(PAST, 15, 59))
    assert not cut.admits_moment(new_york(PAST, 16, 30))
    assert not cut.admits_moment(date(2026, 6, 2))


@pytest.mark.parametrize(("as_of", "kept"), [(RUN_DAY, True), (date(2026, 1, 1), False)])
async def test_stored_evidence_after_the_as_of_is_hidden_from_pools_and_agents(
    tmp_path: Path, as_of: date, kept: bool
) -> None:
    context = context_for(tmp_path, {FILING_URL: RELEASE}, as_of=as_of, question=NVDA_QUESTION)
    pool = edge_pools(context, ["edge:nvda>tsmc:supplier:exposure"], {})["nvda>tsmc:supplier"]
    assert (TSMC_CLAIM in [e.evidence_id for e in pool]) is kept
    tsmc_quote = context.kb.evidence([TSMC_CLAIM])[0].claim.quote
    slot = context.slots()["edge:nvda>tsmc:supplier:exposure"]
    assert (tsmc_quote in evidence_quotes(context, slot)) is kept
    tools = tools_for(context, ["kb_lookup"])
    looked = await tools.execute("kb_lookup", {"entity": "Nvidia", "counterparty": "TSMC"})
    assert (tsmc_quote in looked.text) is kept


async def test_edgar_fetch_refuses_a_page_dated_after_the_as_of(tmp_path: Path) -> None:
    context = context_for(tmp_path, {IR_URL: RELEASE}, as_of=PAST, dated=date(2026, 6, 2))
    outcome = await tools_for(context, ["edgar_fetch"]).execute(
        "edgar_fetch", {"url": IR_URL, "find": "customer"}
    )
    assert outcome.is_error
    assert "as-of" in outcome.text
    assert CUSTOMER not in outcome.text


@pytest.mark.parametrize(
    ("mode", "refusal", "extracted"),
    [
        ("late", "as-of", []),
        ("thin", "not found", []),
        ("extracted", PROVIDER_TEXT, [[IR_URL]]),
    ],
)
async def test_the_analogue_path_refuses_late_pages_and_provider_text(
    tmp_path: Path, mode: str, refusal: str, extracted: list[list[str]]
) -> None:
    provider = parallel()
    late = mode == "late"
    context = context_for(
        tmp_path,
        {IR_URL: RELEASE if late else SHELL},
        as_of=PAST if late else RUN_DAY,
        providers=[provider],
        dated=date(2026, 6, 2) if late else None,
    )
    if mode == "extracted":
        await context.store().read(IR_URL)
    proposed = ProposedEvent(
        company="Arista Networks",
        yf_symbol="ANET",
        event_date=date(2026, 5, 1),
        features=[],
        source_url=IR_URL,
        quote=CUSTOMER,
    )
    slot = next(s for s in context.working_spec().slots if s.kind == SlotKind.ANALOGUE_SET)
    filled, added = await add_analogues(context, slot, AnalogueFindings([proposed], "m"))
    events = await drained(context)
    reasons = [e.reason or "" for e in events if isinstance(e, EvidenceAdded)]
    assert (filled, added) == (None, [])
    assert len(reasons) == 1
    assert refusal in reasons[0]
    assert provider.extracted == extracted
