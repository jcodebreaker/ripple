from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from ripple_contracts.enums import ShockClass, SourceTier
from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Document, EventRecord, FilingMeta
from ripple_research.state.documents import DocumentStore
from ripple_research.text.names import is_mentioned, resolve_name
from ripple_research.verify.events import DUPLICATE, event_session, known_event, tag_follows_name
from ripple_research.verify.sessions import (
    NEW_YORK,
    holidays,
    reaction_session,
    session_on_or_after,
    sessions_apart,
)
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import analogue_entity, annual_meta, research_kb

EXTRA = (
    ("aapl", "Apple Inc.", "Apple", "AAPL", "0000320193", "Apple Inc"),
    ("quanta", "Quanta Computer Inc.", "Quanta", "QCI", "", "Quanta Computer"),
    ("orcl", "Oracle Corporation", "Oracle", "ORCL", "0001341439", "Oracle Corp"),
    ("cohr", "Coherent Corp.", "Coherent", "COHR", "0000820318", "Coherent Corp"),
    (
        "crdo",
        "Credo Technology Group Holding Ltd",
        "Credo",
        "CRDO",
        "0001807794",
        "Credo Technology",
    ),
    ("googl", "Alphabet Inc.", "Alphabet", "GOOGL", "0001652044", "Google"),
    ("amzn", "Amazon.com, Inc.", "Amazon", "AMZN", "0001018724", "Amazon Web Services"),
)
UNIVERSE = [*research_kb().list_entities(), *(analogue_entity(row) for row in EXTRA)]
BY_ID = {e.entity_id: e for e in UNIVERSE}


@pytest.mark.parametrize(
    "name",
    [
        "Apple Hospitality REIT",
        "Meta Materials Inc.",
        "Quanta Services",
        "Oracle Financial Services",
        "Coherent Logix",
        "Credo Brands",
        "Alphabet Soup Inc",
        "Amazon River Co",
    ],
)
def test_other_companies_sharing_a_common_word_do_not_resolve(name: str) -> None:
    assert resolve_name(name, UNIVERSE) == []


@pytest.mark.parametrize(
    ("name", "entity_id"),
    [
        ("Apple Inc.", "aapl"),
        ("Apple", "aapl"),
        ("nvidia corp", "nvda"),
        ("Microsoft Corporation", "msft"),
        ("Google", "googl"),
        ("Meta Platforms, Inc.", "meta"),
        ("Taiwan Semiconductor Manufacturing Company Limited", "tsmc"),
    ],
)
def test_full_names_resolve(name: str, entity_id: str) -> None:
    assert [e.entity_id for e in resolve_name(name, UNIVERSE)] == [entity_id]


@pytest.mark.parametrize(
    ("text", "entity_id", "named"),
    [
        ("Competitive intel suggests demand is soft.", "intc", False),
        ("You can google it.", "googl", False),
        ("The Latin alphabet has letters.", "googl", False),
        ("We sailed along the Amazon River.", "amzn", False),
        ("We follow a Coherent strategy.", "cohr", False),
        ("Shares of Meta Materials Inc. fell.", "meta", False),
        ("Ask the Delphi Oracle about it.", "orcl", False),
        ("The board of Apple Hospitality REIT met.", "aapl", False),
        ("Customers such as Quanta Services, Inc. buy cable.", "quanta", False),
        ("We sell to Apple Inc. and others.", "aapl", True),
        ("We sell to Apple and others.", "aapl", True),
        ("Our customers include Oracle, Dell and HP.", "orcl", True),
        ("Intel Corporation reported results.", "intc", True),
        ("Revenue from Google Cloud rose.", "googl", False),
        ("Revenue from Google rose.", "googl", True),
    ],
)
def test_common_phrases_are_not_mentions(text: str, entity_id: str, named: bool) -> None:
    assert is_mentioned(text, BY_ID[entity_id]) is named


def test_the_exchange_tag_must_follow_the_named_company() -> None:
    text = (
        "Acme Robotics (NASDAQ: ACME) said its CEO resigned today. Acme partners with "
        "Beta Systems, Inc. (NYSE: BETA) on sensors."
    )
    assert tag_follows_name(text, "Acme Robotics", "ACME")
    assert tag_follows_name(text, "Beta Systems", "BETA")
    assert not tag_follows_name(text, "Gamma Widgets", "BETA")
    assert not tag_follows_name(text, "Acme Robotics", "BETA")
    assert not tag_follows_name(text, "", "ACME")


def test_trading_calendar() -> None:
    assert date(2025, 4, 18) in holidays(2025)
    assert date(2025, 6, 19) in holidays(2025)
    assert date(2021, 6, 18) not in holidays(2021)
    assert date(2021, 12, 24) in holidays(2021)
    assert date(2022, 12, 26) in holidays(2022)
    assert session_on_or_after(date(2025, 1, 9)) == date(2025, 1, 10)
    assert session_on_or_after(date(2024, 3, 29)) == date(2024, 4, 1)
    assert session_on_or_after(date(2024, 5, 4)) == date(2024, 5, 6)
    assert sessions_apart(date(2024, 3, 28), date(2024, 4, 1)) == 1
    assert sessions_apart(date(2024, 1, 1), date(2024, 6, 1)) > 31


@pytest.mark.parametrize(
    ("moment", "session"),
    [
        (datetime(2023, 2, 1, 16, 5, tzinfo=NEW_YORK), date(2023, 2, 2)),
        (datetime(2023, 2, 1, 16, 0, tzinfo=NEW_YORK), date(2023, 2, 2)),
        (datetime(2023, 2, 1, 15, 59, tzinfo=NEW_YORK), date(2023, 2, 1)),
        (datetime(2023, 2, 1, 21, 5, tzinfo=UTC), date(2023, 2, 2)),
        (datetime(2024, 5, 3, 17, 30, tzinfo=NEW_YORK), date(2024, 5, 6)),
        (datetime(2024, 3, 28, 16, 30, tzinfo=NEW_YORK), date(2024, 4, 1)),
        (datetime(2024, 5, 4, 9, 0, tzinfo=NEW_YORK), date(2024, 5, 6)),
    ],
)
def test_acceptance_times_map_to_reaction_sessions(moment: datetime, session: date) -> None:
    assert reaction_session(moment) == session


def test_event_sessions_for_other_sources() -> None:
    accepted = datetime(2023, 2, 1, 16, 5, tzinfo=NEW_YORK)
    assert event_session(accepted, "", "", date(2023, 2, 1)) == date(2023, 2, 2)
    closing = "Results released after the market close on February 1, 2023."
    assert event_session(None, closing, "", date(2023, 2, 1)) == date(2023, 2, 2)
    market = "The company will report after market close."
    assert event_session(None, "", market, date(2024, 3, 28)) == date(2024, 4, 1)
    assert event_session(None, "Released today.", "", date(2024, 5, 4)) == date(2024, 5, 6)
    assert event_session(None, "Released today.", "", date(2024, 5, 3)) == date(2024, 5, 3)


def record(event_id: str, when: date, source: str = "https://www.sec.gov/a") -> EventRecord:
    return EventRecord(
        event_id=event_id,
        shock_class=ShockClass.KEY_PERSON_DEPARTURE,
        entity_id="intc",
        yf_symbol="INTC",
        name="Intel CEO resigns",
        event_date=when,
        features={},
        source_url=source,
        quote="q" * 30,
    )


def test_duplicates_are_caught_within_one_session_in_any_order() -> None:
    fresh = record("evt_new", date(2024, 4, 1))
    other = record("evt_old_other", date(2024, 3, 28), "https://www.sec.gov/b")
    same = record("evt_old_same", date(2024, 3, 28))
    exact = record("evt_new", date(2024, 4, 1))
    assert known_event([other], fresh) == DUPLICATE
    assert known_event([record("evt_far", date(2024, 3, 20))], fresh) is None
    for existing in ([other, same, exact], [exact, same, other]):
        assert known_event(existing, fresh) == exact
    for existing in ([other, same], [same, other]):
        assert known_event(existing, fresh) == same


class FailingFilings(FakeFilingSource):
    async def filing_meta(self, url: str) -> FilingMeta | None:
        raise ExternalSourceError("the index page is unavailable")


def document(url: str, tier: SourceTier) -> Document:
    return Document(
        doc_id="doc_" + "a" * 16,
        url=url,
        title="t",
        publisher="SEC EDGAR",
        tier=tier,
        published_at=date(2023, 2, 1),
        fetched_at=datetime(2026, 12, 4, tzinfo=UTC),
        sha256="a" * 64,
        storage_path="x",
    )


async def test_the_store_reads_filing_meta_from_the_filing_source(tmp_path: Path) -> None:
    url = "https://www.sec.gov/Archives/a.htm"
    filing = document(url, SourceTier.FILING)
    ir = document("https://investor.atmeta.com/a", SourceTier.COMPANY_IR)
    meta = annual_meta("0001326801", url=url)
    store = DocumentStore(FakeFilingSource(tmp_path, meta={url: meta}), InMemoryKB())
    assert await store.filing_meta(filing) == meta
    assert await store.filing_meta(ir) is None
    failing = DocumentStore(FailingFilings(tmp_path), InMemoryKB())
    assert await failing.filing_meta(filing) is None
    elsewhere = {url: annual_meta("0001326801", url=url + "x")}
    moved = DocumentStore(FakeFilingSource(tmp_path, meta=elsewhere), InMemoryKB())
    assert await moved.filing_meta(filing) is None
