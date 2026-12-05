import sqlite3
from contextlib import closing
from pathlib import Path

from typer.testing import CliRunner

from ripple_testing import cli as dev_cli
from ripple_testing.goldens.database import file_sha256, frozen_database_problem, recorded_sha256


def small_database(path: Path) -> Path:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE edge (edge_id TEXT, p_exists REAL)")
        connection.execute("INSERT INTO edge VALUES ('a>b:supplier', 0.7)")
    return path


def test_freeze_copies_the_database_and_prints_its_digest(tmp_path: Path) -> None:
    source = small_database(tmp_path / "live db.db")
    target = tmp_path / "goldens" / "frozen.db"
    arguments = ["freeze-golden-db", "--source", str(source), "--target", str(target)]
    result = CliRunner().invoke(dev_cli.cli, arguments)
    assert result.exit_code == 0, result.output
    assert file_sha256(target) in result.output
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT p_exists FROM edge").fetchall() == [(0.7,)]


def test_freeze_without_a_live_database_keeps_the_frozen_copy(tmp_path: Path) -> None:
    target = small_database(tmp_path / "frozen.db")
    before = file_sha256(target)
    arguments = [
        "freeze-golden-db",
        "--source",
        str(tmp_path / "absent.db"),
        "--target",
        str(target),
    ]
    result = CliRunner().invoke(dev_cli.cli, arguments)
    assert result.exit_code == 0
    assert "keep their frozen copy" in result.output
    assert file_sha256(target) == before


def test_a_recorded_copy_passes_and_a_different_one_is_refused(tmp_path: Path) -> None:
    frozen = small_database(tmp_path / "frozen.db")
    record = tmp_path / "record.json"
    assert recorded_sha256(record) is None
    assert frozen_database_problem(frozen, record, update=True) is None
    assert recorded_sha256(record) == file_sha256(frozen)
    assert frozen_database_problem(frozen, record, update=False) is None
    with closing(sqlite3.connect(frozen)) as connection, connection:
        connection.execute("UPDATE edge SET p_exists = 0.98")
    problem = frozen_database_problem(frozen, record, update=False)
    assert problem is not None
    assert "make golden-update" in problem
