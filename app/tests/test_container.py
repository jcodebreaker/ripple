import sys
from pathlib import Path
from types import ModuleType

import pytest
from app_support import client_for

from ripple_app.api.app import create_app
from ripple_app.container import REPORTS_DIR, build_real_container, resolve_mode
from ripple_app.errors import ContainerError
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import RunRequest
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import Viewer
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.app.container import FAKE_FILINGS_DIR


class Recorder:
    def __init__(self) -> None:
        self.kb = InMemoryKB()
        self.engine = create_engine()
        self.filings = FakeFilingSource(FAKE_FILINGS_DIR)
        self.calls: list[str] = []
        self.orchestrator_args: tuple[object, ...] = ()
        self.judging: tuple[object, object] = (None, None)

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
        self,
        kb: KnowledgeBase,
        engine: Engine,
        viewer: Viewer,
        filings: FilingSource,
        settings: Settings,
        profiles: object = None,
        judge_applier: object = None,
        judgements: object = None,
    ) -> "Recorder":
        self.calls.append("create_orchestrator")
        self.orchestrator_args = (kb, engine, viewer, filings, settings)
        self.judging = (judge_applier, judgements)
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
        profile_store=lambda kb: None,
        filing_index=lambda filings: None,
        judgement_store=lambda kb: kb,
    )
    stub_package(monkeypatch, "ripple_engine", create_engine=fake.create_engine)
    stub_package(
        monkeypatch,
        "ripple_research",
        create_orchestrator=fake.create_orchestrator,
        ProfileServices=object,
        resolve_research_mode=lambda s: ResearchMode.LIVE,
        provider_order=lambda settings, parallel, anthropic: ["anthropic"],
    )
    return fake


def test_create_app_wires_the_four_factories(recorder: Recorder, tmp_path: Path) -> None:
    settings = Settings(_env_file=None, db_path=tmp_path / "ripple.db")
    app = create_app(settings)
    with client_for(app) as client:
        container = app.state.services.container
        assert container.kb is recorder.kb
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
    kb, engine, viewer, filings, given = recorder.orchestrator_args
    assert (kb, engine, filings, given) == (
        recorder.kb,
        recorder.engine,
        recorder.filings,
        settings,
    )
    assert isinstance(viewer, SnapshotViewer)
    assert recorder.judging == (recorder.engine, recorder.kb)


def test_explicit_mode_wins_and_auto_needs_a_resolver(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert resolve_mode(Settings(_env_file=None, research_mode="offline")) == "offline"
    assert resolve_mode(Settings(_env_file=None, research_mode="auto")) == "live"
    stub_package(monkeypatch, "ripple_research")
    assert resolve_mode(Settings(_env_file=None, research_mode="auto")) == "offline"


def test_missing_package_or_factory_is_a_typed_error(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "ripple_engine", None)
    with pytest.raises(ContainerError, match="ripple_engine"):
        build_real_container(Settings(_env_file=None))
    stub_package(monkeypatch, "ripple_engine", create_engine=recorder.create_engine)
    monkeypatch.delattr(sys.modules["ripple_data"], "open_kb")
    with pytest.raises(ContainerError, match="ripple_data"):
        build_real_container(Settings(_env_file=None))


def test_reports_dir_does_not_depend_on_the_working_directory() -> None:
    assert REPORTS_DIR.is_absolute()
    assert REPORTS_DIR.parts[-2:] == ("data", "reports")
