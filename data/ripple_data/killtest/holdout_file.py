import fcntl
import json
import os
from pathlib import Path

import structlog

from ripple_data.errors import DataError

HOLDOUT_FILE = "kill_test_holdout.json"

log = structlog.get_logger("ripple_data.killtest")


class HoldoutAlreadyScoredError(DataError):
    pass


class Reservation:
    def __init__(self, path: Path, handle: int) -> None:
        self.path = path
        self.handle: int | None = handle

    def _take(self) -> int:
        if self.handle is None:
            raise DataError(f"the reservation of {self.path} is already used")
        handle, self.handle = self.handle, None
        return handle

    def write(self, body: dict[str, object]) -> None:
        handle = self._take()
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(body, indent=2) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            self.path.unlink(missing_ok=True)
            raise

    def release(self) -> None:
        if self.handle is None:
            return
        handle = self._take()
        try:
            if os.fstat(handle).st_size == 0:
                self.path.unlink(missing_ok=True)
                log.warning("holdout_reservation_released", path=str(self.path))
        finally:
            os.close(handle)


def _same_file(handle: int, path: Path) -> bool:
    try:
        found = path.stat()
    except FileNotFoundError:
        return False
    mine = os.fstat(handle)
    return (found.st_dev, found.st_ino) == (mine.st_dev, mine.st_ino)


def _create(path: Path) -> int:
    return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)


def _open_new(path: Path) -> int:
    for _ in range(2):
        try:
            return _create(path)
        except FileExistsError:
            if not _drop_if_stale(path):
                break
    raise HoldoutAlreadyScoredError(f"{path} exists; the holdout is scored once only")


def reserve_holdout(path: Path) -> Reservation:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = _open_new(path)
    fcntl.flock(handle, fcntl.LOCK_EX)
    if not _same_file(handle, path):
        os.close(handle)
        raise HoldoutAlreadyScoredError(f"{path} was removed while it was being reserved")
    return Reservation(path, handle)


def _drop_if_stale(path: Path) -> bool:
    try:
        stream = path.open("rb")
    except FileNotFoundError:
        return True
    with stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if os.fstat(stream.fileno()).st_size or not _same_file(stream.fileno(), path):
            return False
        path.unlink(missing_ok=True)
    log.warning("stale_holdout_reservation_removed", path=str(path))
    return True


def stored_holdout(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    text = path.read_text("utf-8")
    if not text.strip():
        if _drop_if_stale(path):
            return None
        text = path.read_text("utf-8")
    if not text.strip():
        raise DataError(f"{path} is reserved by a holdout run that has not finished")
    loaded: dict[str, object] = json.loads(text)
    return loaded
