import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from ripple_contracts.judgement import (
    SEAL_GENESIS,
    FreezeManifest,
    SealedJudgement,
    seal_is_valid,
    seal_matches_freeze,
)

type DayKey = tuple[str, date]

NOT_ON_CHAIN = "is not on the seal chain"
FORKED = "shares its previous hash with another record"
BAD_SEAL = "fails its seal check (chain link, seal hash, pack hash, key or effects)"
REPEATED = "repeats a hub and day already sealed"
UNREADABLE = "cannot be read as a valid sealed judgement"
MISNAMED = "is stored under a file name that does not match its hub and day"


@dataclass
class Seals:
    valid: dict[DayKey, SealedJudgement] = field(default_factory=dict)
    broken: dict[DayKey, str] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)

    def problem(self, hub: str, day: date) -> str | None:
        return self.broken.get((hub, day))


def record_problem(record: SealedJudgement, freezes: Sequence[FreezeManifest]) -> str | None:
    if not any(seal_matches_freeze(record, f) for f in freezes):
        return "was sealed under another freeze manifest"
    return None


def file_key(path: Path) -> DayKey | None:
    day, _, hub = path.stem.partition("_")
    try:
        return (hub, date.fromisoformat(day)) if hub else None
    except ValueError:
        return None


def content_key(text: str) -> DayKey | None:
    try:
        body = json.loads(text)
        hub, day = body["hub_id"], body["day"]
        return (hub, date.fromisoformat(day)) if isinstance(hub, str) and hub else None
    except (ValueError, TypeError, KeyError):
        return None


def read_records(directory: Path) -> tuple[list[SealedJudgement], dict[DayKey, str], list[str]]:
    records: list[SealedJudgement] = []
    broken: dict[DayKey, str] = {}
    unreadable: list[str] = []
    if not directory.is_dir():
        return records, broken, unreadable
    for path in sorted(directory.glob("*.json")):
        try:
            text = path.read_text("utf-8")
        except (OSError, ValueError):
            text = ""
        try:
            record = SealedJudgement.model_validate_json(text)
        except ValidationError:
            unreadable.append(path.name)
            key = content_key(text) or file_key(path)
            if key is not None:
                broken[key] = UNREADABLE
            continue
        if file_key(path) != (record.hub_id, record.day):
            broken[(record.hub_id, record.day)] = MISNAMED
            continue
        records.append(record)
    return records, broken, unreadable


def _mark(seals: Seals, records: list[SealedJudgement], reason: str) -> None:
    for record in records:
        seals.broken.setdefault((record.hub_id, record.day), reason)


def chain_seals(records: list[SealedJudgement], freezes: Sequence[FreezeManifest]) -> Seals:
    seals = Seals()
    following: dict[str, list[SealedJudgement]] = defaultdict(list)
    for record in records:
        following[record.prev_hash].append(record)
    reached: set[int] = set()
    current = SEAL_GENESIS
    while current in following:
        options = following[current]
        if len(options) > 1:
            _mark(seals, options, FORKED)
            reached.update(id(r) for r in options)
            break
        record = options[0]
        reached.add(id(record))
        key = (record.hub_id, record.day)
        if not seal_is_valid(record, current):
            seals.broken.setdefault(key, BAD_SEAL)
            break
        if key in seals.valid:
            seals.broken[key] = REPEATED
            seals.valid.pop(key)
            break
        problem = record_problem(record, freezes)
        if problem is not None:
            seals.broken.setdefault(key, problem)
            break
        seals.valid[key] = record
        current = record.seal_hash
    _mark(seals, [r for r in records if id(r) not in reached], NOT_ON_CHAIN)
    return seals


def load_seals(directory: Path, freezes: Sequence[FreezeManifest]) -> Seals:
    records, broken, unreadable = read_records(directory)
    seals = chain_seals(records, freezes)
    for key, reason in broken.items():
        seals.valid.pop(key, None)
        seals.broken.setdefault(key, reason)
    seals.unreadable = unreadable
    return seals
