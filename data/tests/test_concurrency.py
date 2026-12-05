import fcntl
import gc
import os
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from pathlib import Path

import pytest

from ripple_contracts.errors import RippleError
from ripple_contracts.models import Edge
from ripple_data.errors import StorageConflictError, StorageError
from ripple_data.kb.db import Database
from ripple_data.kb.store import SqliteKB
from ripple_testing.data import load_mini_into, make_entry
from ripple_testing.mini_kb import load_mini_kb

WRITES = 40
READS = 80


class Workers:
    def __init__(self, kb: SqliteKB, edge: Edge, ids: list[str]) -> None:
        self.kb = kb
        self.edge = edge
        self.ids = ids
        self.errors: Counter[str] = Counter()
        self.torn: list[int] = []
        self.lock = threading.Lock()

    def guarded(self, label: str, action: Callable[[], object]) -> None:
        try:
            action()
        except RippleError as error:
            with self.lock:
                self.errors[label + type(error).__name__ + str(error)[:60]] += 1

    def ledger_writer(self, k: int) -> None:
        for i in range(WRITES):
            self.guarded(
                "ledger ", partial(self.kb.ledger_append, make_entry(f"run_{k:02d}_{i:04d}"))
            )

    def edge_writer(self, k: int) -> None:
        for i in range(WRITES):
            moved = self.edge.recorded_at + timedelta(seconds=k * 1000 + i + 1)
            update = {"recorded_at": moved, "exposure_mean": 0.1 + (i % 7) / 100}
            changed = self.edge.model_copy(update=update)
            self.guarded("edge ", partial(self.kb.upsert_edge, changed))

    def read_once(self) -> None:
        current = [e for e in self.kb.edges_between(self.ids) if e.edge_id == self.edge.edge_id]
        self.kb.ledger_entries(5)
        self.kb.evidence(current[0].evidence_ids if current else [])
        if len(current) != 1:
            with self.lock:
                self.torn.append(len(current))

    def reader(self) -> None:
        for _ in range(READS):
            self.guarded("read ", self.read_once)


def _run_all(threads: list[threading.Thread]) -> None:
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_threads_share_one_kb_without_errors_or_torn_reads(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "t.db", tmp_path / "docs")
    data = load_mini_kb()
    load_mini_into(kb, data)
    edge = data.edges[0]
    workers = Workers(kb, edge, [e.entity_id for e in data.entities])
    threads = [threading.Thread(target=workers.ledger_writer, args=(k,)) for k in range(2)]
    threads += [threading.Thread(target=workers.edge_writer, args=(k,)) for k in range(2)]
    threads += [threading.Thread(target=workers.reader) for _ in range(3)]
    _run_all(threads)
    assert dict(workers.errors) == {}
    assert workers.torn == []
    seqs = [r[0] for r in kb.connection.execute("SELECT seq FROM forecast_ledger ORDER BY seq")]
    assert seqs == list(range(1, 2 * WRITES + 1))
    assert kb.ledger_verify()
    current = kb.connection.execute(
        "SELECT COUNT(*) FROM edge WHERE edge_id = ? AND superseded_at IS NULL "
        "AND valid_to IS NULL",
        (edge.edge_id,),
    ).fetchone()[0]
    assert current == 1
    kb.close()


BATCH = 10
PROC_FDS = Path("/proc/self/fd")
F_GETPATH: int = getattr(fcntl, "F_GETPATH", 50)


def _target(fd: int) -> str:
    try:
        if PROC_FDS.is_dir():
            return os.readlink(PROC_FDS / str(fd))
        return fcntl.fcntl(fd, F_GETPATH, bytes(1024)).rstrip(b"\0").decode()
    except OSError:
        return ""


def _open_files(root: Path) -> int:
    prefix = str(root.resolve())
    return sum(_target(int(fd)).startswith(prefix) for fd in os.listdir("/dev/fd"))


def _batch(kb: SqliteKB) -> None:
    threads = [threading.Thread(target=kb.ledger_entries, args=(1,)) for _ in range(BATCH)]
    _run_all(threads)
    del threads
    gc.collect()


def test_short_lived_threads_do_not_leak_connections(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "t.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    gc.collect()
    assert _open_files(tmp_path) > 0
    _batch(kb)
    files_after_one_batch = _open_files(tmp_path)
    for _ in range(19):
        _batch(kb)
        assert kb.database.open_connections == 1
    assert _open_files(tmp_path) < files_after_one_batch + BATCH
    kb.close()
    gc.collect()
    assert kb.database.open_connections == 0
    assert _open_files(tmp_path) == 0


def _broken_commit(db: Database) -> None:
    with db.transaction():
        db.execute("PRAGMA defer_foreign_keys=ON")
        db.execute("INSERT INTO edge_evidence VALUES (999, 'clm_missing', 1.0)")


def test_failed_commit_rolls_back_and_resets(tmp_path: Path) -> None:
    db = Database(tmp_path / "c.db")
    with pytest.raises(StorageConflictError):
        _broken_commit(db)
    assert not db.connection.in_transaction
    with db.transaction():
        db.execute("CREATE TABLE IF NOT EXISTS probe (x INTEGER)")
    assert db.execute("SELECT COUNT(*) FROM edge_evidence").fetchone()[0] == 0
    db.close()


class Querier:
    def __init__(self, kb: SqliteKB) -> None:
        self.kb = kb
        self.started = threading.Barrier(9)
        self.outcomes: Counter[str] = Counter()
        self.lock = threading.Lock()

    def run(self) -> None:
        self.started.wait()
        try:
            while True:
                rows = self.kb.connection.execute("SELECT * FROM forecast_ledger").fetchall()
                self.kb.list_entities()
                assert rows is not None
        except RippleError as error:
            label = type(error).__name__ + (" closed" if "closed" in str(error) else "")
        except sqlite3.Error as error:
            label = "unexpected " + type(error).__name__
        with self.lock:
            self.outcomes[label] += 1


def test_close_leaves_other_threads_queries_intact(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "t.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    for k in range(4):
        kb.ledger_append(make_entry(f"run_{k:02d}"))
    querier = Querier(kb)
    threads = [threading.Thread(target=querier.run) for _ in range(8)]
    for thread in threads:
        thread.start()
    querier.started.wait()
    kb.close()
    for thread in threads:
        thread.join()
    gc.collect()
    assert dict(querier.outcomes) == {"StorageError closed": 8}
    assert kb.database.open_connections == 0
    with pytest.raises(StorageError, match="closed"):
        kb.list_entities()
