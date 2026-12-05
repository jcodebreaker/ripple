import sqlite3
import threading
import weakref
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

from ripple_contracts.errors import ExternalSourceError
from ripple_data.errors import StorageConflictError, StorageError

BUSY_TIMEOUT_S = 30.0

type Params = Sequence[object]


def schema_sql() -> str:
    return resources.files("ripple_data").joinpath("schema.sql").read_text("utf-8")


def storage_error(error: sqlite3.Error, action: str) -> StorageError | StorageConflictError:
    if isinstance(error, sqlite3.IntegrityError):
        return StorageConflictError(f"{action} broke a constraint: {error}")
    return StorageError(f"{action} failed: {error}")


def open_connection(path: Path, *, create_schema: bool) -> sqlite3.Connection:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            str(path), isolation_level=None, check_same_thread=False, timeout=BUSY_TIMEOUT_S
        )
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_S * 1000)}")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        if create_schema:
            connection.executescript(schema_sql())
    except (sqlite3.Error, OSError) as error:
        raise ExternalSourceError(f"cannot open knowledge base at {path}: {error}") from error
    return connection


def connect(path: Path) -> sqlite3.Connection:
    return open_connection(path, create_schema=True)


class _Holder:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.release: weakref.finalize[[sqlite3.Connection], _Holder] | None = None


class _Registry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.guard = threading.Lock()
        self.opened: set[sqlite3.Connection] = set()
        self.closed = False

    def add(self, connection: sqlite3.Connection) -> None:
        with self.guard:
            if self.closed:
                connection.close()
                raise StorageError(f"knowledge base at {self.path} is closed")
            self.opened.add(connection)

    def release(self, connection: sqlite3.Connection) -> None:
        with self.guard:
            self.opened.discard(connection)
        connection.close()

    def mark_closed(self) -> None:
        with self.guard:
            self.closed = True


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.write_lock = threading.RLock()
        self._local = threading.local()
        self._registry = _Registry(path)
        self._hold(open_connection(path, create_schema=True))

    @property
    def open_connections(self) -> int:
        with self._registry.guard:
            return len(self._registry.opened)

    @property
    def connection(self) -> sqlite3.Connection:
        holder: _Holder | None = getattr(self._local, "holder", None)
        if self._registry.closed:
            self._drop()
            raise StorageError(f"knowledge base at {self.path} is closed")
        if holder is None:
            holder = self._hold(open_connection(self.path, create_schema=False))
        return holder.connection

    def _hold(self, connection: sqlite3.Connection) -> _Holder:
        self._registry.add(connection)
        holder = _Holder(connection)
        holder.release = weakref.finalize(holder, self._registry.release, connection)
        self._local.holder = holder
        return holder

    def _drop(self) -> None:
        holder: _Holder | None = getattr(self._local, "holder", None)
        self._local.holder = None
        self._local.depth = 0
        if holder is not None and holder.release is not None:
            holder.release()

    def execute(self, sql: str, params: Params = ()) -> sqlite3.Cursor:
        try:
            return self.connection.execute(sql, params)
        except sqlite3.Error as error:
            raise storage_error(error, sql.split(" ", 1)[0]) from error

    def executemany(self, sql: str, rows: Iterable[Params]) -> sqlite3.Cursor:
        try:
            return self.connection.executemany(sql, rows)
        except sqlite3.Error as error:
            raise storage_error(error, sql.split(" ", 1)[0]) from error

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._scope("BEGIN IMMEDIATE"):
            yield

    @contextmanager
    def snapshot(self) -> Iterator[None]:
        with self._scope("BEGIN DEFERRED"):
            yield

    @contextmanager
    def _scope(self, begin: str) -> Iterator[None]:
        depth = int(getattr(self._local, "depth", 0))
        if depth:
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth = depth
            return
        self.execute(begin)
        self._local.depth = 1
        try:
            yield
        except BaseException:
            self._local.depth = 0
            self._rollback()
            raise
        self._local.depth = 0
        try:
            self.execute("COMMIT")
        except (StorageError, StorageConflictError):
            self._rollback()
            raise

    def _rollback(self) -> None:
        holder: _Holder | None = getattr(self._local, "holder", None)
        if holder is None or not holder.connection.in_transaction:
            return
        try:
            holder.connection.execute("ROLLBACK")
        except sqlite3.Error as error:
            raise storage_error(error, "ROLLBACK") from error

    def close(self) -> None:
        self._registry.mark_closed()
        self._drop()
