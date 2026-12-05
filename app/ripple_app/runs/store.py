import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Literal

from ripple_contracts.enums import ResearchMode, Stage
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import RunEvent, RunSummary

RUN_DDL = """
CREATE TABLE IF NOT EXISTS run (
  run_id TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  stage TEXT,
  n_runs INTEGER,
  research_mode TEXT NOT NULL,
  parent_run_id TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT,
  cost_usd REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS run_event (
  run_id TEXT NOT NULL REFERENCES run(run_id),
  seq INTEGER NOT NULL,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);
"""

SELECT_RUN = (
    "SELECT run_id, question, title, status, stage, n_runs, created_at, research_mode"
    " FROM run WHERE run_id = ?"
)
SELECT_RUNS = (
    "SELECT run_id, question, title, status, stage, n_runs, created_at, research_mode"
    " FROM run ORDER BY created_at DESC, rowid DESC LIMIT ?"
)
UPDATES = {
    "title": "UPDATE run SET title = ? WHERE run_id = ?",
    "mode": "UPDATE run SET research_mode = ? WHERE run_id = ?",
    "progress": "UPDATE run SET stage = ?, n_runs = ? WHERE run_id = ?",
    "finish": "UPDATE run SET status = ?, finished_at = ?, cost_usd = ? WHERE run_id = ?",
}
SELECT_SNAPSHOT = (
    "SELECT seq, ts, payload_json FROM run_event"
    " WHERE run_id = ? AND type = 'sim.snapshot'"
    " AND (? IS NULL OR json_extract(payload_json, '$.snapshot.version') = ?)"
    " ORDER BY json_extract(payload_json, '$.snapshot.version') DESC, seq DESC LIMIT 1"
)
type RunStatus = Literal["running", "done", "error"]
type SummaryRow = tuple[object, ...]
STATUSES: dict[object, RunStatus] = {"running": "running", "done": "done", "error": "error"}


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) else None


def _summary(row: SummaryRow) -> RunSummary:
    run_id, question, title, status, stage, n_runs, created_at, mode = row
    return RunSummary(
        run_id=str(run_id),
        question=str(question),
        title=str(title),
        status=STATUSES[status],
        stage=None if stage is None else Stage(str(stage)),
        n_runs=_optional_int(n_runs),
        created_at=datetime.fromisoformat(str(created_at)),
        research_mode=ResearchMode(str(mode)),
    )


def _event(run_id: str, seq: int, ts: str, payload: str) -> RunEvent:
    return RunEvent.model_validate(
        {"run_id": run_id, "seq": seq, "ts": ts, "event": json.loads(payload)}
    )


class RunStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(RUN_DDL)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create_run(
        self,
        run: RunSummary,
        parent_run_id: str | None,
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO run (run_id, question, title, status, research_mode, parent_run_id,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    run.run_id,
                    run.question,
                    run.title,
                    run.status,
                    run.research_mode.value,
                    parent_run_id,
                    run.created_at.isoformat(),
                ),
            )

    def set_title(self, run_id: str, title: str) -> None:
        self._update(run_id, "title", (title,))

    def set_mode(self, run_id: str, mode: ResearchMode) -> None:
        self._update(run_id, "mode", (mode.value,))

    def set_progress(self, run_id: str, stage: Stage, n_runs: int) -> None:
        self._update(run_id, "progress", (stage.value, n_runs))

    def finish(self, run_id: str, status: RunStatus, at: datetime, cost_usd: float) -> None:
        self._update(run_id, "finish", (status, at.isoformat(), cost_usd))

    def get_run(self, run_id: str) -> RunSummary:
        with self._lock:
            row = self._db.execute(SELECT_RUN, (run_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"unknown run {run_id}")
        return _summary(row)

    def list_runs(self, limit: int) -> list[RunSummary]:
        with self._lock:
            rows = self._db.execute(SELECT_RUNS, (limit,)).fetchall()
        return [_summary(row) for row in rows]

    def running_run_ids(self) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id FROM run WHERE status = 'running' ORDER BY created_at"
            ).fetchall()
        return [str(row[0]) for row in rows]

    def append_event(self, event: RunEvent) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO run_event (run_id, seq, ts, type, payload_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    event.run_id,
                    event.seq,
                    event.ts.isoformat(),
                    event.event.type,
                    event.event.model_dump_json(),
                ),
            )

    def events_after(self, run_id: str, after: int) -> list[RunEvent]:
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, ts, payload_json FROM run_event WHERE run_id = ? AND seq > ?"
                " ORDER BY seq",
                (run_id, after),
            ).fetchall()
        return [_event(run_id, int(seq), str(ts), str(payload)) for seq, ts, payload in rows]

    def snapshot_event(self, run_id: str, version: int | None) -> RunEvent | None:
        with self._lock:
            row = self._db.execute(SELECT_SNAPSHOT, (run_id, version, version)).fetchone()
        if row is None:
            return None
        seq, ts, payload = row
        return _event(run_id, int(seq), str(ts), str(payload))

    def last_seq(self, run_id: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM run_event WHERE run_id = ?", (run_id,)
            ).fetchone()
        return int(row[0])

    def _update(self, run_id: str, statement: str, values: tuple[str | int | float, ...]) -> None:
        with self._lock:
            self._db.execute(UPDATES[statement], (*values, run_id))
