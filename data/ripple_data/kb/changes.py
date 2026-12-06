from pydantic import ValidationError

from ripple_contracts.profile import GENESIS_HASH, GraphChange, chain_change, chain_valid
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text


class ChangeLog:
    def __init__(self, database: Database) -> None:
        self._log_db = database

    def append_change(self, change: GraphChange) -> GraphChange:
        db = self._log_db
        with db.write_lock, db.transaction():
            last = db.execute(
                "SELECT seq, entry_hash FROM graph_change ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = 1 if last is None else int(last[0]) + 1
            chained = chain_change(change, seq, GENESIS_HASH if last is None else str(last[1]))
            db.execute(
                "INSERT INTO graph_change VALUES (?,?,?,?,?,?,?,?)",
                (
                    chained.seq,
                    chained.change_id,
                    dt_text(chained.at),
                    chained.subject_kind.value,
                    chained.subject_id,
                    chained.model_dump_json(),
                    chained.prev_hash,
                    chained.entry_hash,
                ),
            )
            db.execute(
                "INSERT INTO graph_change_head VALUES (1, ?, ?) ON CONFLICT (id) "
                "DO UPDATE SET seq = excluded.seq, entry_hash = excluded.entry_hash",
                (chained.seq, chained.entry_hash),
            )
        return chained

    def _head_matches(self, changes: list[GraphChange]) -> bool:
        head = self._log_db.execute("SELECT seq, entry_hash FROM graph_change_head").fetchone()
        if head is None or not changes:
            return head is None and not changes
        return (int(head[0]), str(head[1])) == (changes[-1].seq, changes[-1].entry_hash)

    def changes(self, subject_id: str | None = None) -> list[GraphChange]:
        if subject_id is None:
            rows = self._log_db.execute("SELECT change_json FROM graph_change ORDER BY seq")
        else:
            rows = self._log_db.execute(
                "SELECT change_json FROM graph_change WHERE subject_id = ? ORDER BY seq",
                (subject_id,),
            )
        return [GraphChange.model_validate_json(str(r[0])) for r in rows.fetchall()]

    def verify_changes(self) -> bool:
        rows = self._log_db.execute("SELECT * FROM graph_change ORDER BY seq").fetchall()
        try:
            changes = [GraphChange.model_validate_json(str(r["change_json"])) for r in rows]
        except ValidationError:
            return False
        for row, change in zip(rows, changes, strict=True):
            stored = (row["seq"], row["change_id"], row["subject_id"], row["entry_hash"])
            if stored != (change.seq, change.change_id, change.subject_id, change.entry_hash):
                return False
        return chain_valid(changes) and self._head_matches(changes)
