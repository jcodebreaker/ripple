import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from ripple_contracts.enums import ShockClass
from ripple_contracts.errors import ExternalSourceError, NotFoundError
from ripple_contracts.models import Bar, Edge
from ripple_contracts.testing.mini_kb import load_mini_kb
from ripple_data.db import Database, connect
from ripple_data.documents import make_document
from ripple_data.errors import StorageConflictError, StorageError
from ripple_data.kb.edge_versions import is_visible, same_content
from ripple_data.kb.sqlite_kb import SqliteKB

TABLES = {
    "entity",
    "document",
    "fetch_cache",
    "claim",
    "edge",
    "edge_evidence",
    "price_bar",
    "market_state",
    "event",
    "event_reaction",
    "model_param",
    "spec_version",
    "snapshot",
    "forecast_ledger",
    "query_ledger",
    "run",
    "run_event",
}


def test_schema_creates_every_table(tmp_path: Path) -> None:
    connection = connect(tmp_path / "fresh.db")
    names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names >= TABLES
    connection.close()
    again = connect(tmp_path / "fresh.db")
    again.close()


def test_connect_reports_unusable_paths(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ExternalSourceError):
        connect(blocker / "kb.db")


def test_transaction_rolls_back_and_nests(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db")
    insert = "INSERT INTO price_bar VALUES (?, '2026-01-01', 1, 1, 1, 't')"

    def failing_write() -> None:
        with database.transaction():
            database.execute(insert, ("S",))
            with database.transaction(), database.snapshot():
                database.execute(insert, ("T",))
            raise RuntimeError

    with pytest.raises(RuntimeError):
        failing_write()
    assert database.execute("SELECT COUNT(*) FROM price_bar").fetchone()[0] == 0
    with database.transaction():
        database.executemany(insert, [("A",), ("B",)])
    with pytest.raises(StorageConflictError):
        database.execute(insert, ("A",))
    with pytest.raises(StorageError):
        database.executemany("INSERT INTO nowhere VALUES (?)", [(1,)])
    database.close()
    with pytest.raises(StorageError):
        database.execute("SELECT 1")


def test_bitemporal_history_survives_reopen(mini_sqlite: SqliteKB, tmp_path: Path) -> None:
    old = mini_sqlite.edges_between(["nvda", "tsmc"])[0]
    new = old.model_copy(
        update={"exposure_mean": 0.3, "recorded_at": datetime(2027, 3, 1, tzinfo=UTC)}
    )
    mini_sqlite.upsert_edge(new)
    mini_sqlite.close()
    reopened = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    assert reopened.edges_between(["nvda", "tsmc"]) == [new]
    earlier = reopened.edges_between(["nvda", "tsmc"], as_of=date(2027, 1, 1))
    assert earlier[0].exposure_mean == old.exposure_mean
    assert reopened.graph.has_version(new)
    assert not reopened.graph.has_version(new.model_copy(update={"valid_from": date(2001, 1, 1)}))
    reopened.close()


def test_upsert_requires_stored_claims(mini_sqlite: SqliteKB) -> None:
    edge = mini_sqlite.edges_between(["nvda", "tsmc"])[0]
    with pytest.raises(NotFoundError):
        mini_sqlite.upsert_edge(edge.model_copy(update={"evidence_ids": ["clm_unknown"]}))


def test_missing_market_data_raises(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "empty.db", tmp_path / "docs")
    with pytest.raises(NotFoundError):
        kb.theme_vol_daily()
    with pytest.raises(NotFoundError):
        kb.market_state(["nvda"])
    assert kb.events(ShockClass.CUSTOMER_SPEND_CUT) == []
    kb.close()


def test_bars_round_trip_and_fingerprint(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "bars.db", tmp_path / "docs")
    bars = [
        Bar(symbol="SPY", day=date(2026, 1, d), close=1.0 + d, adj_close=1.0 + d, volume=5.0)
        for d in (2, 5)
    ]
    assert kb.market.put_bars(bars, "test") == 2
    assert kb.market.bars("SPY") == bars
    assert kb.market.symbols() == ["SPY"]
    assert kb.market.fingerprint() == (2, "2026-01-05")
    kb.close()


def test_add_event_computes_reactions_when_missing(mini_sqlite: SqliteKB) -> None:
    event = mini_sqlite.events(ShockClass.KEY_PERSON_DEPARTURE)[0]
    reactions = list(event.reactions)
    mini_sqlite.event_store.reactions = lambda _: reactions
    stored = mini_sqlite.add_event(event.model_copy(update={"event_id": "evt_x", "reactions": []}))
    assert stored.reactions == reactions


def test_fetch_cache_and_text_fallback(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "c.db", tmp_path / "docs")
    text = "Cached filing text for a test."
    document = make_document(
        url="https://www.sec.gov/x.htm",
        text=text,
        title="x",
        publisher="SEC EDGAR",
        form_type="10-K",
        tier=load_mini_kb().documents[0].document.tier,
        published_at=date(2026, 1, 1),
        fetched_at=datetime(2026, 1, 2, tzinfo=UTC),
        docs_dir=tmp_path / "docs",
    )
    assert kb.documents.cached(document.url) is None
    kb.documents.store(document.url, document, text)
    assert kb.documents.cached(document.url) == (document, text)
    moved = tmp_path / "elsewhere"
    shutil.move(str(tmp_path / "docs"), str(moved))
    kb.close()
    other = SqliteKB(tmp_path / "c.db", tmp_path / "missing")
    with pytest.raises(NotFoundError):
        other.document_text(document.doc_id)
    other.close()


def test_sqlite_rejects_writes_to_closed_connection(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "x.db", tmp_path / "docs")
    kb.close()
    with pytest.raises(StorageError):
        kb.list_entities()


def test_graph_as_of_a_day_sees_only_edges_recorded_before_the_new_york_open() -> None:
    edge = load_mini_kb().edges[0].model_copy(update={"valid_from": date(2026, 1, 1)})
    day = date(2026, 12, 7)
    before_open = edge.model_copy(update={"recorded_at": datetime(2026, 12, 7, 14, 29, tzinfo=UTC)})
    at_open = edge.model_copy(update={"recorded_at": datetime(2026, 12, 7, 14, 30, tzinfo=UTC)})
    assert is_visible(before_open, day)
    assert not is_visible(at_open, day)
    assert is_visible(at_open, date(2026, 12, 8))
    replaced_at_open = before_open.model_copy(update={"superseded_at": at_open.recorded_at})
    assert is_visible(replaced_at_open, day)
    assert not is_visible(replaced_at_open, date(2026, 12, 8))
    summer = edge.model_copy(update={"recorded_at": datetime(2026, 7, 6, 13, 29, tzinfo=UTC)})
    assert is_visible(summer, date(2026, 7, 6))
    assert not is_visible(
        summer.model_copy(update={"recorded_at": summer.recorded_at.replace(minute=30)}),
        date(2026, 7, 6),
    )


def test_an_edge_is_visible_from_its_valid_from_day() -> None:
    edge = (
        load_mini_kb()
        .edges[0]
        .model_copy(
            update={
                "valid_from": date(2026, 12, 7),
                "recorded_at": datetime(2026, 12, 1, tzinfo=UTC),
            }
        )
    )
    assert is_visible(edge, date(2026, 12, 7))
    assert not is_visible(edge, date(2026, 12, 6))


def test_same_content_compares_evidence_too() -> None:
    edge = load_mini_kb().edges[0]
    assert same_content(edge, edge.model_copy(update={"superseded_at": edge.recorded_at}))
    other = edge.model_copy(update={"evidence_ids": [*edge.evidence_ids, "clm_other"]})
    assert not same_content(edge, other)
    assert not same_content(edge, edge.model_copy(update={"p_exists": 0.1}))


def test_kb_timestamps_must_carry_a_time_zone() -> None:
    edge = load_mini_kb().edges[0]
    body = edge.model_dump()
    body["recorded_at"] = datetime(2026, 12, 4)
    with pytest.raises(ValidationError):
        Edge.model_validate(body)
    body["recorded_at"] = edge.recorded_at
    body["superseded_at"] = datetime(2026, 12, 5)
    with pytest.raises(ValidationError):
        Edge.model_validate(body)
