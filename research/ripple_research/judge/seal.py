import contextlib
import fcntl
import json
import os
import tempfile
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

from pydantic import ValidationError

from ripple_contracts.errors import ValidationFailed
from ripple_contracts.judgement import (
    SEAL_GENESIS,
    FreezeManifest,
    JudgementSet,
    JudgePack,
    SealedJudgement,
    seal_is_valid,
    seal_judgement,
)

SEAL_GLOB = "*.json"
LOCK_NAME = ".seal.lock"
PARTIAL_SUFFIX = ".partial"


class SealError(ValidationFailed):
    pass


def seal_name(day: date, hub_id: str) -> str:
    return f"{day.isoformat()}_{hub_id}.json"


def read_seal(path: Path) -> SealedJudgement:
    try:
        return SealedJudgement.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValidationError) as error:
        raise SealError(f"cannot read sealed judgement {path.name}: {error}") from error


def chain(directory: Path) -> list[SealedJudgement]:
    records = [read_seal(p) for p in sorted(directory.glob(SEAL_GLOB))]
    by_prev = {r.prev_hash: r for r in records}
    if len(by_prev) != len(records):
        raise SealError("two sealed judgements claim the same predecessor")
    ordered: list[SealedJudgement] = []
    prev = SEAL_GENESIS
    while prev in by_prev:
        record = by_prev[prev]
        if not seal_is_valid(record, prev):
            raise SealError(f"sealed judgement {record.day} {record.hub_id} does not verify")
        ordered.append(record)
        prev = record.seal_hash
    if len(ordered) != len(records):
        raise SealError("the sealed judgements do not form one chain")
    return ordered


class SealWriter:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def records(self) -> list[SealedJudgement]:
        if not self._directory.is_dir():
            return []
        return chain(self._directory)

    def sealed(self, name: str) -> bool:
        return (self._directory / name).exists()

    def head(self) -> str:
        records = self.records()
        return records[-1].seal_hash if records else SEAL_GENESIS

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        self._directory.mkdir(parents=True, exist_ok=True)
        with (self._directory / LOCK_NAME).open("a") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SealError("another sealer is writing to this folder") from error
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _publish(self, path: Path, payload: str) -> None:
        handle, staged = tempfile.mkstemp(
            dir=self._directory, prefix=f".{path.stem}.", suffix=PARTIAL_SUFFIX
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(staged, path)
            except FileExistsError as error:
                raise SealError(f"{path.name} is already sealed") from error
        finally:
            Path(staged).unlink(missing_ok=True)
        folder = os.open(self._directory, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)

    def write(
        self,
        pack: JudgePack,
        judgement_set: JudgementSet,
        freeze: FreezeManifest,
        model_created_at: datetime | None,
        sealed_at: datetime,
    ) -> SealedJudgement:
        path = self._directory / seal_name(pack.as_of, pack.hub_id)
        with self._locked():
            if path.exists():
                raise SealError(
                    f"{path.name} is already sealed; sealed records are never rewritten"
                )
            record = seal_judgement(
                pack, judgement_set, freeze, model_created_at, sealed_at, self.head()
            )
            payload = json.dumps(record.model_dump(mode="json"), indent=1, sort_keys=True) + "\n"
            self._publish(path, payload)
        return record
