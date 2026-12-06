import json
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ripple_data import cli
from ripple_data.build import SEED_DIR
from ripple_data.errors import SeedInvalidError
from ripple_data.kb.store import SqliteKB
from ripple_data.seeding.files import EDGES_FILE, SeedFiles
from ripple_data.seeding.lock import (
    LOCK_FILE,
    LOCK_HEAD,
    chain_problems,
    extend_lock,
    head_of,
    read_lock,
)
from ripple_data.seeding.verify import verify_seed
from ripple_testing.data_seed import Record, append_seed, copy_seed, edit_seed, load_edges, recorded

EDGE = "aapl>amkr:supplier"


NEWEST_LOCKED = "2026-12-05T05:18:00Z"


def _lock_head(files: SeedFiles) -> str:
    locked = read_lock(files.root)
    assert locked is not None
    return head_of(locked)


def test_seed_appends_a_chain_of_versions(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    seeded = files.edges()
    assert load_edges(files, kb) == len(seeded)
    append_seed(files, EDGE, "FY2025", recorded(30, 0.8))
    append_seed(files, EDGE, "FY2025", recorded(40, 0.85))
    report = verify_seed(files)
    assert report.ok, report.problems
    assert len(report.unlocked) == 2
    assert report.counts["edges"] == len({e.edge_id for e in seeded if e.valid_to is None})
    assert report.counts["edge_versions"] == len(seeded) + 2
    assert load_edges(files, kb) == 2
    versions = kb.database.execute(
        "SELECT recorded_at, superseded_at, p_exists FROM edge WHERE edge_id = ? "
        "ORDER BY recorded_at",
        (EDGE,),
    ).fetchall()
    assert [datetime.fromisoformat(r[0]).minute for r in versions] == [0, 30, 40]
    assert [r[1] is None for r in versions] == [False, False, True]
    assert versions[2][2] == 0.85
    assert load_edges(files, kb) == 0
    added, head = extend_lock(files.root, files.edges())
    assert added == 2
    assert head != LOCK_HEAD
    assert any("not the pinned head" in p for p in verify_seed(files).problems)
    relocked = verify_seed(files, lock_head=head)
    assert relocked.ok
    assert relocked.unlocked == []
    kb.close()


def test_locked_versions_cannot_be_edited_or_removed(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    edit_seed(files, EDGE, "FY2025", lambda r: r.update(p_exists=0.8))
    path = files.root / EDGES_FILE
    lines = path.read_text("utf-8").splitlines()
    path.write_text("\n".join(line for line in lines if "qcom>amkr" not in line) + "\n")
    problems = verify_seed(files).problems
    assert any(EDGE in p and "was edited" in p for p in problems)
    assert any("qcom>amkr" in p and "was removed" in p for p in problems)
    with pytest.raises(ValueError, match="append-only"):
        extend_lock(files.root, files.edges())


def _drop_lock_lines(files: SeedFiles, edge_id: str) -> None:
    path = files.root / LOCK_FILE
    lines = path.read_text("utf-8").splitlines()
    path.write_text("\n".join(x for x in lines if json.loads(x)["edge_id"] != edge_id) + "\n")


def test_an_edit_cannot_be_laundered_by_dropping_its_lock_line(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    edit_seed(files, "nvda>tsmc:supplier", "FY2025", lambda r: r.update(valid_from="2024-06-01"))
    _drop_lock_lines(files, "nvda>tsmc:supplier")
    problems = verify_seed(files).problems
    assert any("does not chain" in p for p in problems)
    assert any("not after the newest locked version" in p for p in problems)
    with pytest.raises(ValueError, match=r"does not chain|newest locked"):
        extend_lock(files.root, files.edges())


def test_a_rebuilt_chain_fails_the_pinned_head(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    edit_seed(files, "nvda>tsmc:supplier", "FY2025", lambda r: r.update(derivation="edited"))
    (files.root / LOCK_FILE).unlink()
    assert any("missing or empty" in p for p in verify_seed(files).problems)
    with pytest.raises(ValueError, match="--init"):
        extend_lock(files.root, files.edges())
    (files.root / LOCK_FILE).write_text("", "utf-8")
    with pytest.raises(ValueError, match="--init"):
        extend_lock(files.root, files.edges())
    added, head = extend_lock(files.root, files.edges(), init=True)
    assert added == len(files.edges())
    assert any("not the pinned head" in p for p in verify_seed(files).problems)
    with pytest.raises(ValueError, match="already exists"):
        extend_lock(files.root, files.edges(), init=True)
    assert head == _lock_head(files)


def test_the_committed_lock_is_a_chain_with_the_pinned_head() -> None:
    files = SeedFiles(SEED_DIR)
    assert _lock_head(files) == LOCK_HEAD
    locked = read_lock(files.root)
    assert locked is not None
    assert chain_problems(locked, LOCK_HEAD) == []


def test_new_versions_must_follow_the_newest_locked_version(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def at_newest(record: Record) -> None:
        record["recorded_at"] = NEWEST_LOCKED
        record["p_exists"] = 0.8

    def between(record: Record) -> None:
        record["recorded_at"] = "2026-12-04T12:00:00Z"
        record["p_exists"] = 0.8

    append_seed(files, EDGE, "FY2025", at_newest)
    append_seed(files, "qcom>amkr:supplier", "FY2025", between)
    append_seed(files, "msft>crdo:supplier", "FY2025", lambda r: None)
    problems = verify_seed(files).problems
    assert any(EDGE in p and "not after the newest locked version" in p for p in problems)
    assert any("qcom>amkr" in p and "not after the newest locked version" in p for p in problems)
    assert any("msft>crdo" in p and "current versions" in p for p in problems)


def test_loader_refuses_a_stored_version_whose_content_changed(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    append_seed(files, EDGE, "FY2025", recorded(30, 0.8))
    assert load_edges(files, kb) == 238
    edit_seed(
        files,
        EDGE,
        "FY2025",
        lambda r: r.update(p_exists=0.75) if "T05:30" in str(r["recorded_at"]) else None,
    )
    assert verify_seed(files).ok
    with pytest.raises(SeedInvalidError, match="append-only"):
        load_edges(files, kb)
    kb.close()


def test_lock_seed_command_appends_and_prints_the_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = copy_seed(tmp_path)
    monkeypatch.setattr(cli, "SEED_DIR", files.root)
    runner = CliRunner()
    assert "locked 0 new" in runner.invoke(cli.app, ["lock-seed"]).output
    append_seed(files, EDGE, "FY2025", recorded(30, 0.8))
    listed = runner.invoke(cli.app, ["verify-seed"])
    assert listed.exit_code == 0
    assert "not yet locked" in listed.output
    locked = runner.invoke(cli.app, ["lock-seed"])
    assert "locked 1 new" in locked.output
    assert f"pin it as LOCK_HEAD in seeding/lock.py: {_lock_head(files)}" in locked.output
    (files.root / LOCK_FILE).unlink()
    refused = runner.invoke(cli.app, ["lock-seed"])
    assert refused.exit_code == 1
    assert "--init" in refused.output
    assert runner.invoke(cli.app, ["lock-seed", "--init"]).exit_code == 0
