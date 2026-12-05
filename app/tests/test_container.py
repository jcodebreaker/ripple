import sys
from pathlib import Path
from types import ModuleType

import pytest
from app_support import client_for

from ripple_app.container import (
    REPORTS_DIR,
    build_container,
    build_real_container,
    fakes_db_path,
    resolve_mode,
)
from ripple_app.errors import ContainerError
from ripple_app.main import create_app
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import RunRequest
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_contracts.testing import FakeEngine, FakeFilingSource, InMemoryKB

FILINGS = Path(__file__).resolve().parents[1] / "ripple_app" / "fake_filings"


class Recorder:
    def __init__(self) -> None:
        self.kb = InMemoryKB()
        self.engine = FakeEngine()
        self.filings = FakeFilingSource(FILINGS)
        self.calls: list[str] = []
        self.orchestrator_args: tuple[object, ...] = ()

    def open_kb(self, settings: Settings) -> KnowledgeBase:
        self.calls.append("open_kb")
        return self.kb

    def open_filing_source(self, settings: Settings) -> FilingSource:
        self.calls.append("open_filing_source")
        return self.filings

    def create_engine(self) -> Engine:
        self.calls.append("create_engine")
        return self.engine

    def create_orchestrator(
        self, kb: KnowledgeBase, engine: Engine, filings: FilingSource, settings: Settings
    ) -> "Recorder":
        self.calls.append("create_orchestrator")
        self.orchestrator_args = (kb, engine, filings, settings)
        return self

    def run(self, request: RunRequest) -> None:
        raise NotImplementedError


def stub_package(monkeypatch: pytest.MonkeyPatch, name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    fake = Recorder()
    stub_package(
        monkeypatch,
        "ripple_data",
        open_kb=fake.open_kb,
        open_filing_source=fake.open_filing_source,
    )
    stub_package(monkeypatch, "ripple_engine", create_engine=fake.create_engine)
    stub_package(
        monkeypatch,
        "ripple_research",
        create_orchestrator=fake.create_orchestrator,
        resolve_research_mode=lambda s: ResearchMode.LIVE,
    )
    return fake


def test_create_app_wires_the_four_factories(recorder: Recorder, tmp_path: Path) -> None:
    settings = Settings(_env_file=None, use_fakes=False, db_path=tmp_path / "ripple.db")
    app = create_app(settings)
    with client_for(app) as client:
        container = app.state.services.container
        assert container.kb is recorder.kb
        assert container.engine is recorder.engine
        assert container.filings is recorder.filings
        assert container.orchestrator is recorder
        assert container.runs_db_path == tmp_path / "ripple.db"
        assert client.get("/api/health").json()["research_mode"] == "live"
    assert recorder.calls == [
        "open_kb",
        "open_filing_source",
        "create_engine",
        "create_orchestrator",
    ]
    assert recorder.orchestrator_args == (recorder.kb, recorder.engine, recorder.filings, settings)


def test_explicit_mode_wins(recorder: Recorder) -> None:
    assert resolve_mode(Settings(_env_file=None, research_mode="offline")) == "offline"
    assert resolve_mode(Settings(_env_file=None, research_mode="auto")) == "live"


def test_auto_mode_without_resolver_is_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_package(monkeypatch, "ripple_research")
    assert resolve_mode(Settings(_env_file=None, research_mode="auto")) == "offline"


def test_missing_factory_is_a_typed_error(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(sys.modules["ripple_data"], "open_kb")
    with pytest.raises(ContainerError):
        build_real_container(Settings(_env_file=None))


def test_missing_package_is_a_typed_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "ripple_engine", None)
    with pytest.raises(ContainerError, match="ripple_engine"):
        build_real_container(Settings(_env_file=None))


def test_reports_dir_does_not_depend_on_the_working_directory() -> None:
    assert REPORTS_DIR.is_absolute()
    assert REPORTS_DIR.parts[-2:] == ("data", "reports")


def test_fakes_container_uses_its_own_database(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, use_fakes=True, db_path=tmp_path / "ripple.db")
    container = build_container(settings)
    assert container.uses_fakes
    assert container.runs_db_path == tmp_path / "ripple_fakes.db"
    assert fakes_db_path(Settings(_env_file=None, db_path=Path("x"))) == Path("x_fakes.db")
