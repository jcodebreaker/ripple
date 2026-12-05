import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from ripple_testing.goldens.core import render

CHUNK = 1 << 20


def file_sha256(path: Path) -> str:
    found = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            found.update(chunk)
    return found.hexdigest()


def freeze_database(source: Path, target: Path) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    reader = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    with closing(reader), closing(sqlite3.connect(partial)) as writer:
        reader.backup(writer)
    partial.replace(target)
    return file_sha256(target)


def recorded_sha256(record: Path) -> str | None:
    if not record.is_file():
        return None
    body = json.loads(record.read_text("utf-8"))
    found = body.get("sha256") if isinstance(body, dict) else None
    return found if isinstance(found, str) else None


def frozen_database_problem(frozen: Path, record: Path, update: bool) -> str | None:
    found = file_sha256(frozen)
    if update:
        record.write_text(render({"sha256": found}), "utf-8")
        return None
    expected = recorded_sha256(record)
    if found == expected:
        return None
    return (
        f"{frozen} has sha256 {found}, but the goldens were recorded from {expected}. "
        "Restore that copy, or run make golden-update in a change whose only purpose is "
        "to move the kill-test numbers."
    )
