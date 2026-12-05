import shutil
import sqlite3
from pathlib import Path

import pytest

from ripple_contracts.testing.ledger_chain import chain_entry as reference_chain
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.ledger import GENESIS_HASH, chain_entry
from ripple_data.testing import make_entry


def test_hash_matches_the_contract_reference() -> None:
    entry = make_entry("run_a")
    assert chain_entry(entry, 1, GENESIS_HASH) == reference_chain(entry, 1, GENESIS_HASH)


def test_ledger_refuses_update_and_delete(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "l.db", tmp_path / "docs")
    kb.ledger_append(make_entry("run_a"))
    with pytest.raises(sqlite3.DatabaseError):
        kb.connection.execute("UPDATE forecast_ledger SET run_id = 'x'")
    with pytest.raises(sqlite3.DatabaseError):
        kb.connection.execute("DELETE FROM forecast_ledger")
    assert kb.ledger_verify() is True
    assert kb.ledger_entries(0) == []
    kb.close()


def _tampered_copy(tmp_path: Path, row: tuple[object, ...]) -> SqliteKB:
    kb = SqliteKB(tmp_path / "l.db", tmp_path / "docs")
    kb.ledger_append(make_entry("run_a"))
    kb.ledger_append(make_entry("run_b"))
    kb.close()
    shutil.copy(tmp_path / "l.db", tmp_path / "copy.db")
    raw = sqlite3.connect(tmp_path / "copy.db")
    raw.execute("INSERT INTO forecast_ledger VALUES (?,?,?,?,?,?,?,?)", row)
    raw.commit()
    raw.close()
    return SqliteKB(tmp_path / "copy.db", tmp_path / "docs")


def test_verify_detects_a_forged_row(tmp_path: Path) -> None:
    forged = make_entry("run_c").model_copy(update={"seq": 3, "prev_hash": "f" * 64})
    row = (
        3,
        "led_x",
        "2026-12-04T00:00:00+00:00",
        "run_c",
        "run_c:v3",
        forged.model_dump_json(),
        "f" * 64,
        "e" * 64,
    )
    copy = _tampered_copy(tmp_path, row)
    assert copy.ledger_verify() is False
    copy.close()
    original = SqliteKB(tmp_path / "l.db", tmp_path / "docs")
    assert original.ledger_verify() is True
    original.close()


def test_verify_detects_unreadable_and_inconsistent_rows(tmp_path: Path) -> None:
    garbage = (3, "led_x", "t", "run_c", "s", "{}", "f" * 64, "e" * 64)
    copy = _tampered_copy(tmp_path, garbage)
    assert copy.ledger_verify() is False
    copy.close()


def test_verify_detects_a_well_chained_row_with_a_wrong_column(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "l.db", tmp_path / "docs")
    first = kb.ledger_append(make_entry("run_a"))
    kb.close()
    chained = chain_entry(make_entry("run_b"), 2, first.entry_hash)
    row = (
        2,
        chained.ledger_id,
        "t",
        "someone_else",
        chained.snapshot_id,
        chained.model_dump_json(),
        chained.prev_hash,
        chained.entry_hash,
    )
    raw = sqlite3.connect(tmp_path / "l.db")
    raw.execute("INSERT INTO forecast_ledger VALUES (?,?,?,?,?,?,?,?)", row)
    raw.commit()
    raw.close()
    reopened = SqliteKB(tmp_path / "l.db", tmp_path / "docs")
    assert reopened.ledger_verify() is False
    reopened.close()
