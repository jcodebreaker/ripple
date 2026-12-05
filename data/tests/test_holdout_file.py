import fcntl
import json
import threading
from pathlib import Path

import pytest

from ripple_data.errors import DataError
from ripple_data.killtest import holdout_file
from ripple_data.killtest.holdout_file import (
    HOLDOUT_FILE,
    HoldoutAlreadyScoredError,
    Reservation,
    reserve_holdout,
)


def test_two_holdout_runs_cannot_both_reserve(tmp_path: Path) -> None:
    path = tmp_path / "reports" / HOLDOUT_FILE
    start = threading.Barrier(8)
    won: list[Reservation] = []
    lost: list[str] = []

    def attempt() -> None:
        start.wait()
        try:
            won.append(reserve_holdout(path))
        except HoldoutAlreadyScoredError as error:
            lost.append(str(error))

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(won) == 1
    assert len(lost) == 7
    won[0].release()
    won[0].release()
    assert not path.exists()


def test_a_failed_write_removes_the_reservation_and_closes_once(tmp_path: Path) -> None:
    path = tmp_path / HOLDOUT_FILE
    reservation = reserve_holdout(path)
    with pytest.raises(TypeError):
        reservation.write({"bad": object()})
    assert not path.exists()
    reservation.release()
    with pytest.raises(DataError, match="already used"):
        reservation.write({})
    written = reserve_holdout(path)
    written.write({"block": {}})
    written.release()
    assert json.loads(path.read_text("utf-8")) == {"block": {}}
    with pytest.raises(HoldoutAlreadyScoredError):
        reserve_holdout(path)


def test_a_stale_check_never_removes_a_file_that_replaced_the_one_it_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / HOLDOUT_FILE
    path.write_text("", "utf-8")
    real = fcntl.flock
    swaps: list[int] = []

    def swap_then_lock(handle: int, operation: int) -> None:
        if not swaps:
            swaps.append(handle)
            path.unlink()
            path.write_text("", "utf-8")
        real(handle, operation)

    monkeypatch.setattr(fcntl, "flock", swap_then_lock)
    with pytest.raises(HoldoutAlreadyScoredError):
        holdout_file.reserve_holdout(path)
    assert path.exists()
