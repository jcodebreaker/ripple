import hashlib
import sqlite3

from pydantic import ValidationError

from ripple_contracts.hashing import canonical_json
from ripple_contracts.models import LedgerEntry
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text

GENESIS_HASH = "0" * 64
HASH_EXCLUDED_FIELDS = frozenset({"entry_hash", "ledger_id"})


def entry_hash(entry: LedgerEntry) -> str:
    payload = entry.prev_hash + canonical_json(entry, HASH_EXCLUDED_FIELDS)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chain_entry(entry: LedgerEntry, seq: int, prev_hash: str) -> LedgerEntry:
    staged = entry.model_copy(update={"seq": seq, "prev_hash": prev_hash})
    digest = entry_hash(staged)
    return staged.model_copy(update={"entry_hash": digest, "ledger_id": "led_" + digest[:12]})


def _row_is_consistent(row: sqlite3.Row, entry: LedgerEntry) -> bool:
    return bool(
        row["seq"] == entry.seq
        and row["ledger_id"] == entry.ledger_id
        and row["run_id"] == entry.run_id
        and row["snapshot_id"] == entry.snapshot_id
        and row["prev_hash"] == entry.prev_hash
        and row["entry_hash"] == entry.entry_hash
        and row["created_at"] == dt_text(entry.created_at)
    )


class Ledger:
    def __init__(self, database: Database) -> None:
        self._db = database

    def append(self, entry: LedgerEntry) -> LedgerEntry:
        with self._db.write_lock, self._db.transaction():
            last = self._db.execute(
                "SELECT seq, entry_hash FROM forecast_ledger ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = 1 if last is None else int(last[0]) + 1
            prev_hash = GENESIS_HASH if last is None else str(last[1])
            chained = chain_entry(entry, seq, prev_hash)
            self._db.execute(
                "INSERT INTO forecast_ledger VALUES (?,?,?,?,?,?,?,?)",
                (
                    chained.seq,
                    chained.ledger_id,
                    dt_text(chained.created_at),
                    chained.run_id,
                    chained.snapshot_id,
                    chained.model_dump_json(),
                    chained.prev_hash,
                    chained.entry_hash,
                ),
            )
        return chained

    def entries(self, limit: int) -> list[LedgerEntry]:
        rows = self._db.execute(
            "SELECT entry_json FROM forecast_ledger ORDER BY seq DESC LIMIT ?", (max(0, limit),)
        ).fetchall()
        return [LedgerEntry.model_validate_json(str(r[0])) for r in rows]

    def verify(self) -> bool:
        prev_hash = GENESIS_HASH
        rows = self._db.execute("SELECT * FROM forecast_ledger ORDER BY seq").fetchall()
        for seq, row in enumerate(rows, start=1):
            try:
                entry = LedgerEntry.model_validate_json(str(row["entry_json"]))
            except ValidationError:
                return False
            if entry.seq != seq or entry.prev_hash != prev_hash:
                return False
            if not _row_is_consistent(row, entry) or entry.entry_hash != entry_hash(entry):
                return False
            if entry.ledger_id != "led_" + entry.entry_hash[:12]:
                return False
            prev_hash = entry.entry_hash
        return True
