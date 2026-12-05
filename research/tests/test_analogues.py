from datetime import date, datetime
from pathlib import Path

import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ResearchMode, ShockClass, SlotKind
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import EventRecord, EvidenceAdded, RunError, RunRequest, Slot
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research.agents.analogue_check import (
    BAD_LENGTH,
    NO_DATE,
    NO_TICKER,
    NOT_FOUND,
    WRONG_DATE,
    add_analogues,
    event_id,
)
from ripple_research.agents.findings import AnalogueFindings
from ripple_research.backends.budget import RunBudget
from ripple_research.question.parse import parse_question
from ripple_research.question.shock import build_shock
from ripple_research.schemas import FeatureTag, ProposedEvent
from ripple_research.state.context import RunContext
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_research.text.dates import first_date, source_date
from ripple_research.verify.events import DUPLICATE
from ripple_research.verify.sessions import NEW_YORK
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import MSFT_QUESTION, FakeClock, annual_meta, research_kb_data

BASE = "https://www.sec.gov/Archives/edgar/data/1/"
DOCS = {
    "meta.txt": (
        "Meta Platforms, Inc. press release, February 1, 2023.\nMeta Platforms reported results. "
        "We expect capital expenditures to be in the range of $30-33 billion, lowered from our "
        "prior estimate of $34-37 billion."
    ),
    "mrvl.txt": (
        "Marvell Technology Group Ltd. (NASDAQ: MRVL) April 5, 2016. Marvell today announced the "
        "departure of its Chief Executive Officer from his management position."
    ),
    "acme.txt": (
        "Acme Widgets Corp. (NASDAQ: ACME) announced on March 3, 2020 that Acme Widgets will cut "
        "its capital spending plan for the year by a third."
    ),
    "plain.txt": "Acme Widgets will cut its capital spending plan for the year by a third, it said",
    "undated.txt": "Meta Platforms said it will cut its capital spending plan for next year.",
    "mmat.txt": (
        "March 1, 2024. Today the board of Meta Materials Inc. (NASDAQ: MMAT) said its CEO "
        "resigned, effective immediately. Meta Materials partners with Beta Systems (NYSE: BETA)."
    ),
}
CUT_QUOTE = "We expect capital expenditures to be in the range of $30-33 billion"


class FailingKB(InMemoryKB):
    def add_event(self, event: EventRecord) -> EventRecord:
        raise ValidationFailed("the event store refused the record")


def timed_filings(tmp_path: Path, accepted: datetime | None) -> FakeFilingSource:
    urls = {BASE + n: n for n in DOCS}
    meta = {
        url: annual_meta("0000000001", None, "8-K", "EX-99.1", url, accepted)
        for url in urls
        if accepted is not None
    }
    return FakeFilingSource(tmp_path, urls, meta)


def context_for(
    tmp_path: Path, kb: InMemoryKB | None = None, accepted: datetime | None = None
) -> RunContext:
    for name, text in DOCS.items():
        (tmp_path / name).write_text(text, "utf-8")
    store_kb = kb or InMemoryKB(research_kb_data())
    filings = timed_filings(tmp_path, accepted)
    clock = FakeClock()
    parsed = parse_question(MSFT_QUESTION, store_kb.list_entities())
    shock = build_shock("shk_test", MSFT_QUESTION, parsed, date(2026, 12, 4))
    context = RunContext(
        request=RunRequest(run_id="run_0000000000e1", question=MSFT_QUESTION),
        settings=Settings(),
        kb=store_kb,
        engine=create_engine(),
        viewer=SnapshotViewer(),
        filings=filings,
        clock=clock,
        log=EventLog("run_0000000000e1", clock),
        mode=ResearchMode.OFFLINE,
        backend=None,
        budget=RunBudget(1.0),
        documents=DocumentStore(filings, store_kb),
    )
    context.spec = context.engine.build_spec(shock, store_kb, context.run_id)
    return context


def proposal(
    company: str, symbol: str, when: date, url: str, quote: str = CUT_QUOTE
) -> ProposedEvent:
    return ProposedEvent(
        company=company,
        yf_symbol=symbol,
        event_date=when,
        features=[FeatureTag(key="onset", value="sudden"), FeatureTag(key="size", value="huge")],
        source_url=url,
        quote=quote,
    )


def analogue_slot(context: RunContext) -> Slot:
    return next(s for s in context.working_spec().slots if s.kind == SlotKind.ANALOGUE_SET)


async def outcomes(
    context: RunContext, proposals: list[ProposedEvent]
) -> tuple[Slot | None, list[EventRecord], list[tuple[bool, str | None]]]:
    slot, added = await add_analogues(
        context, analogue_slot(context), AnalogueFindings(proposals, "replay:claude-sonnet-5-5")
    )
    context.log.close()
    events = [e.event async for e in context.log.drain()]
    found = [(e.accepted, e.reason) for e in events if isinstance(e, EvidenceAdded)]
    return slot, added, found


async def test_kb_company_takes_its_ticker_and_the_source_date(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    meta = proposal("Meta Platforms", "WRONG", date(2023, 2, 2), BASE + "meta.txt")
    slot, added, found = await outcomes(context, [meta])
    assert found == [(True, None)]
    record = added[0]
    assert record.yf_symbol == "META"
    assert record.entity_id == "meta"
    assert record.event_date == date(2023, 2, 1)
    assert record.features == {"onset": "sudden"}
    assert record.event_id == event_id("META", "2023-02-01", ShockClass.CUSTOMER_SPEND_CUT)
    assert slot is not None
    assert slot.analogues is not None
    assert record.event_id in slot.analogues.event_ids


async def test_out_of_universe_companies_need_a_stated_ticker(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    quote = "Acme Widgets will cut its capital spending plan for the year by a third"
    stated = proposal("Acme Widgets", "acme", date(2020, 3, 3), BASE + "acme.txt", quote)
    unstated = proposal("Acme Widgets", "ACME", date(2020, 3, 3), BASE + "plain.txt", quote)
    _, added, found = await outcomes(context, [stated, unstated])
    assert [r.yf_symbol for r in added] == ["ACME"]
    assert added[0].entity_id is None
    assert found == [(True, None), (False, NO_TICKER)]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"quote": "too short"}, BAD_LENGTH),
        ({"quote": "This sentence is not anywhere in the source."}, NOT_FOUND),
        ({"company": "Arista Networks"}, "Arista Networks is not named in or near the quote"),
        ({"event_date": date(2023, 3, 1)}, WRONG_DATE),
    ],
)
async def test_rejection_branches(tmp_path: Path, change: dict[str, object], reason: str) -> None:
    context = context_for(tmp_path)
    base = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "meta.txt")
    slot, added, found = await outcomes(context, [base.model_copy(update=change)])
    assert (slot, added, found) == (None, [], [(False, reason)])


async def test_undated_sources_are_rejected(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    quote = "Meta Platforms said it will cut its capital spending plan for next year."
    undated = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "undated.txt", quote)
    assert (await outcomes(context, [undated]))[2] == [(False, NO_DATE)]


def stored_meta(source_url: str, when: date = date(2023, 2, 2)) -> EventRecord:
    return EventRecord(
        event_id="evt_csc_meta_2023_02",
        shock_class=ShockClass.CUSTOMER_SPEND_CUT,
        entity_id="meta",
        yf_symbol="META",
        name="Meta cuts 2023 capex outlook",
        event_date=when,
        features={"onset": "sudden", "size": "small"},
        source_url=source_url,
        quote=CUT_QUOTE,
    )


async def test_a_nearby_event_from_another_source_is_a_duplicate(tmp_path: Path) -> None:
    kb = InMemoryKB(research_kb_data())
    kb.add_event(stored_meta("https://www.sec.gov/Archives/other.htm"))
    context = context_for(tmp_path, kb)
    meta = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "meta.txt")
    assert (await outcomes(context, [meta]))[2] == [(False, DUPLICATE)]


async def test_an_old_convention_event_from_the_same_source_is_reused(tmp_path: Path) -> None:
    kb = InMemoryKB(research_kb_data())
    stored = stored_meta(BASE + "meta.txt")
    kb.add_event(stored)
    before = kb.events(ShockClass.CUSTOMER_SPEND_CUT)
    context = context_for(tmp_path, kb)
    meta = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "meta.txt")
    slot, added, found = await outcomes(context, [meta])
    assert (added, found) == ([stored], [(True, None)])
    assert kb.events(ShockClass.CUSTOMER_SPEND_CUT) == before
    assert slot is not None


async def test_the_same_event_is_reaccepted_without_storing_it_again(tmp_path: Path) -> None:
    kb = FailingKB(research_kb_data())
    known = EventRecord(
        event_id=event_id("META", "2023-02-01", ShockClass.CUSTOMER_SPEND_CUT),
        shock_class=ShockClass.CUSTOMER_SPEND_CUT,
        entity_id="meta",
        yf_symbol="META",
        name="Meta Platforms",
        event_date=date(2023, 2, 1),
        features={"onset": "sudden"},
        source_url=BASE + "meta.txt",
        quote=CUT_QUOTE,
    )
    InMemoryKB.add_event(kb, known)
    context = context_for(tmp_path, kb)
    meta = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "meta.txt")
    slot, added, found = await outcomes(context, [meta])
    assert added == [known]
    assert found == [(True, None)]
    assert slot is not None


async def test_store_failures_and_blocked_urls_are_reported(tmp_path: Path) -> None:
    context = context_for(tmp_path, FailingKB(research_kb_data()))
    meta = proposal("Meta Platforms", "META", date(2023, 2, 2), BASE + "meta.txt")
    blocked = proposal("Meta Platforms", "META", date(2023, 2, 2), "https://evil.example/x")
    slot, added = await add_analogues(
        context, analogue_slot(context), AnalogueFindings([meta, blocked], "m")
    )
    context.log.close()
    events = [e.event async for e in context.log.drain()]
    assert (slot, added) == (None, [])
    errors = [e.code for e in events if isinstance(e, RunError)]
    assert errors == ["validation_failed", "source_not_allowed"]
    rejected = [e.reason for e in events if isinstance(e, EvidenceAdded)]
    assert rejected == ["the event could not be stored"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Filed on February 1, 2023 after the close.", date(2023, 2, 1)),
        ("Filed on Feb. 1, 2023.", date(2023, 2, 1)),
        ("dated 5 April 2016", date(2016, 4, 5)),
        ("as of 2021-01-08", date(2021, 1, 8)),
        ("on February 30, 2023", None),
        ("no date here", None),
    ],
)
def test_first_date(text: str, expected: date | None) -> None:
    assert first_date(text) == expected


def test_source_date_prefers_the_document() -> None:
    assert source_date(date(2020, 1, 1), "on March 3, 2020", "") == date(2020, 1, 1)
    assert source_date(None, "on March 3, 2020", "May 1, 2019") == date(2020, 3, 3)
    assert source_date(None, "no date", "Header May 1, 2019") == date(2019, 5, 1)
    assert source_date(None, "no date", "x" * 4000 + "May 1, 2019") is None


async def test_an_after_close_acceptance_dates_the_next_session(tmp_path: Path) -> None:
    accepted = datetime(2023, 2, 1, 16, 5, tzinfo=NEW_YORK)
    context = context_for(tmp_path, accepted=accepted)
    meta = proposal("Meta Platforms", "META", date(2023, 2, 1), BASE + "meta.txt")
    _, added, found = await outcomes(context, [meta])
    assert found == [(True, None)]
    assert added[0].event_date == date(2023, 2, 2)
    assert added[0].event_id == event_id("META", "2023-02-02", ShockClass.CUSTOMER_SPEND_CUT)


async def test_a_namesake_takes_its_own_tagged_ticker(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    quote = "said its CEO resigned, effective immediately"
    own = proposal("Meta Materials Inc.", "MMAT", date(2024, 3, 1), BASE + "mmat.txt", quote)
    other = proposal("Gamma Widgets", "BETA", date(2024, 3, 1), BASE + "mmat.txt", quote)
    _, added, found = await outcomes(context, [own, other])
    assert [(r.yf_symbol, r.entity_id) for r in added] == [("MMAT", None)]
    assert found == [(True, None), (False, NO_TICKER)]
