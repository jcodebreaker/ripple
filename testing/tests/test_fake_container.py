from pathlib import Path

from ripple_contracts.settings import Settings
from ripple_testing.app.container import build_fake_container, fakes_db_path


def test_fakes_container_uses_its_own_database(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, db_path=tmp_path / "ripple.db")
    container = build_fake_container(settings)
    assert container.uses_fakes
    assert container.runs_db_path == tmp_path / "ripple_fakes.db"
    assert fakes_db_path(Settings(_env_file=None, db_path=Path("x"))) == Path("x_fakes.db")
