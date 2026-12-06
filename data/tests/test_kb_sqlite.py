import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from ripple_contracts.enums import ShockClass
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Bar, Edge
from ripple_data.doc_ids import make_document
from ripple_data.errors import StaleSpecError, StorageConflictError, StorageError
from ripple_data.kb.db import Database, connect
from ripple_data.kb.edge_versions import is_visible
from ripple_data.kb.store import SqliteKB
from ripple_testing.factories import make_spec
from ripple_testing.mini_kb import load_mini_kb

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


def test_data_defined_kinds_round_trip(mini_sqlite: SqliteKB, tmp_path: Path) -> None:
    old = mini_sqlite.edges_between(["nvda", "tsmc"])[0]
    edge = old.model_copy(update={"type": "licensor", "edge_id": "nvda>tsmc:licensor"})
    mini_sqlite.upsert_edge(Edge.model_validate(edge.model_dump()))
    event = mini_sqlite.events(ShockClass.KEY_PERSON_DEPARTURE)[0]
    outage = event.model_copy(update={"event_id": "evt_outage", "shock_class": "supplier_outage"})
    mini_sqlite.add_event(outage)
    mini_sqlite.close()
    reopened = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    kinds = {e.edge_id: e.type for e in reopened.edges_between(["nvda", "tsmc"])}
    assert kinds["nvda>tsmc:licensor"] == "licensor"
    assert [e.event_id for e in reopened.events("supplier_outage")] == ["evt_outage"]
    reopened.close()


def test_a_spec_saved_by_an_older_version_fails_plainly(mini_sqlite: SqliteKB) -> None:
    spec = make_spec()
    mini_sqlite.save_spec(spec)
    old = json.loads(spec.model_dump_json())
    del old["registry"]
    mini_sqlite.connection.execute("UPDATE spec_version SET spec_json = ?", (json.dumps(old),))
    with pytest.raises(StaleSpecError, match="older version"):
        mini_sqlite.load_spec(spec.run_id)


def test_upsert_requires_stored_claims(mini_sqlite: SqliteKB) -> None:
    edge = mini_sqlite.edges_between(["nvda", "tsmc"])[0]
    with pytest.raises(NotFoundError):
        mini_sqlite.upsert_edge(edge.model_copy(update={"evidence_ids": ["clm_unknown"]}))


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
    future = edge.model_copy(
        update={"valid_from": date(2026, 12, 7), "recorded_at": datetime(2026, 12, 1, tzinfo=UTC)}
    )
    assert is_visible(future, day)
    assert not is_visible(future, date(2026, 12, 6))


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
