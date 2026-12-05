from pathlib import Path

import pytest

from ripple_contracts.settings import Settings


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)


def test_defaults_are_safe() -> None:
    settings = Settings()
    assert settings.db_path == Path("var/ripple.db")
    assert settings.host == "127.0.0.1"
    assert settings.port == 8787
    assert settings.research_mode == "auto"
    assert settings.record_fixture_dir is None
    assert settings.cost_cap_usd == 5.0
    assert settings.sec_user_agent == "Ripple research prototype contact@example.com"
    assert settings.use_fakes is False


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIPPLE_PORT", "9000")
    monkeypatch.setenv("RIPPLE_USE_FAKES", "1")
    settings = Settings()
    assert settings.port == 9000
    assert settings.use_fakes is True


def test_empty_values_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIPPLE_RECORD_FIXTURE_DIR", "")
    assert Settings().record_fixture_dir is None


def test_env_example_lists_every_setting_and_loads(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[2] / ".env.example"
    (tmp_path / ".env").write_text(example.read_text("utf-8"), "utf-8")
    keys = {line.split("=", 1)[0] for line in example.read_text("utf-8").splitlines() if line}
    assert keys == {"RIPPLE_" + name.upper() for name in Settings.model_fields}
    assert Settings().model_dump() == Settings.model_construct().model_dump()
