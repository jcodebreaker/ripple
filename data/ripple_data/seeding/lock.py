import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from ripple_data.seeding.models import SeedEdge

LOCK_FILE = "edges.lock.jsonl"
GENESIS = ""
LOCK_HEAD = "0f4442d2a088e835f8b1d4fc1336bedcbe8a2b6a5beda81114e6935775e04444"

type Key = tuple[str, str, str]


class LockedVersion(BaseModel):
    edge_id: str
    period: str
    valid_from: str
    recorded_at: str
    sha256: str
    previous: str = GENESIS

    @property
    def key(self) -> Key:
        return (self.edge_id, self.valid_from, self.recorded_at)

    @property
    def digest(self) -> str:
        return _digest(self.model_dump())


@dataclass
class LockFindings:
    problems: list[str] = field(default_factory=list)
    unlocked: list[SeedEdge] = field(default_factory=list)


def _digest(body: object) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def version_key(edge: SeedEdge) -> Key:
    return (edge.edge_id, edge.valid_from.isoformat(), edge.recorded_at.isoformat())


def version_hash(edge: SeedEdge) -> str:
    return _digest(edge.model_dump(mode="json"))


def locked_entry(edge: SeedEdge, previous: str) -> LockedVersion:
    edge_id, valid_from, recorded_at = version_key(edge)
    return LockedVersion(
        edge_id=edge_id,
        period=edge.period,
        valid_from=valid_from,
        recorded_at=recorded_at,
        sha256=version_hash(edge),
        previous=previous,
    )


def read_lock(root: Path) -> list[LockedVersion] | None:
    path = root / LOCK_FILE
    if not path.is_file():
        return None
    lines = path.read_text("utf-8").splitlines()
    return [LockedVersion.model_validate_json(line) for line in lines if line.strip()]


def head_of(locked: list[LockedVersion]) -> str:
    return locked[-1].digest if locked else GENESIS


def chain_problems(locked: list[LockedVersion], head: str) -> list[str]:
    if not locked:
        return [f"{LOCK_FILE} is missing or empty"]
    problems = []
    previous = GENESIS
    for number, entry in enumerate(locked, 1):
        if entry.previous != previous:
            problems.append(f"{LOCK_FILE} line {number} does not chain to the line before")
        previous = entry.digest
    if previous != head:
        problems.append(f"{LOCK_FILE} head {previous} is not the pinned head {head}")
    return problems


def _newest(locked: list[LockedVersion]) -> datetime | None:
    return max((datetime.fromisoformat(e.recorded_at) for e in locked), default=None)


def check_lock(edges: list[SeedEdge], locked: list[LockedVersion]) -> LockFindings:
    findings = LockFindings()
    by_key = {version_key(edge): edge for edge in edges}
    for entry in locked:
        where = f"locked version {entry.edge_id} ({entry.period}, {entry.recorded_at})"
        edge = by_key.pop(entry.key, None)
        if edge is None:
            findings.problems.append(f"{where} was removed; the seed is append-only")
        elif version_hash(edge) != entry.sha256:
            findings.problems.append(f"{where} was edited; the seed is append-only")
    newest = _newest(locked)
    for edge in by_key.values():
        aware = edge.recorded_at.tzinfo is not None
        if newest is not None and aware and edge.recorded_at <= newest:
            findings.problems.append(
                f"edge {edge.edge_id} ({edge.period}) is recorded at "
                f"{edge.recorded_at.isoformat()}, not after the newest locked version "
                f"({newest.isoformat()})"
            )
        else:
            findings.unlocked.append(edge)
    return findings


def extend_lock(root: Path, edges: list[SeedEdge], *, init: bool = False) -> tuple[int, str]:
    locked = read_lock(root) or []
    if not locked and not init:
        raise ValueError(f"{LOCK_FILE} is missing or empty; start a new chain only with --init")
    if locked and init:
        raise ValueError(f"{LOCK_FILE} already exists; --init starts a new chain only")
    findings = check_lock(edges, locked)
    problems = findings.problems + (chain_problems(locked, head_of(locked)) if locked else [])
    if problems:
        raise ValueError("; ".join(problems[:5]))
    ordered = sorted(findings.unlocked, key=lambda e: (e.recorded_at, *version_key(e)))
    for edge in ordered:
        locked.append(locked_entry(edge, head_of(locked)))
    lines = [entry.model_dump_json() for entry in locked]
    (root / LOCK_FILE).write_text("\n".join(lines) + "\n", "utf-8")
    return len(ordered), head_of(locked)
