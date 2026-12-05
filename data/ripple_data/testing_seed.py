import json
import shutil
from collections.abc import Callable
from pathlib import Path

from ripple_data.build import SEED_DIR
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.seed_loader import load_seed
from ripple_data.seeding.files import EDGES_FILE, SeedFiles

type Record = dict[str, object]


def copy_seed(tmp_path: Path) -> SeedFiles:
    shutil.copytree(SEED_DIR, tmp_path / "seed")
    return SeedFiles(tmp_path / "seed")


def edit_seed(
    files: SeedFiles, edge_id: str, period: str, change: Callable[[Record], None]
) -> None:
    path = files.root / EDGES_FILE
    lines = path.read_text("utf-8").splitlines()
    for index, line in enumerate(lines):
        record = json.loads(line)
        if record["edge_id"] == edge_id and record["period"] == period:
            change(record)
            lines[index] = json.dumps(record)
    path.write_text("\n".join(lines) + "\n", "utf-8")


def append_seed(
    files: SeedFiles, edge_id: str, period: str, change: Callable[[Record], None]
) -> None:
    path = files.root / EDGES_FILE
    lines = path.read_text("utf-8").splitlines()
    for line in lines:
        record = json.loads(line)
        if record["edge_id"] == edge_id and record["period"] == period:
            change(record)
            lines.append(json.dumps(record))
            break
    path.write_text("\n".join(lines) + "\n", "utf-8")


def recorded(minute: int, p_exists: float | None = None) -> Callable[[Record], None]:
    def change(record: Record) -> None:
        record["recorded_at"] = f"2026-12-05T05:{minute:02d}:00Z"
        if p_exists is not None:
            record["p_exists"] = p_exists

    return change


def load_edges(files: SeedFiles, kb: SqliteKB) -> int:
    return load_seed(kb, files).edges
