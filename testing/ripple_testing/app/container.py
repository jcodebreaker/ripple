from pathlib import Path

from ripple_app.container import REPORTS_DIR, Container
from ripple_contracts.enums import ResearchMode
from ripple_contracts.settings import Settings
from ripple_testing import FakeEngine, FakeFilingSource, InMemoryKB
from ripple_testing.app.fixture_orchestrator import FixtureOrchestrator

FAKE_FILINGS_DIR = Path(__file__).resolve().parent / "fake_filings"


def fakes_db_path(settings: Settings) -> Path:
    path = settings.db_path
    return path.with_name(f"{path.stem}_fakes{path.suffix or '.db'}")


def build_fake_container(settings: Settings) -> Container:
    kb = InMemoryKB()
    engine = FakeEngine()
    return Container(
        settings=settings,
        kb=kb,
        engine=engine,
        filings=FakeFilingSource(FAKE_FILINGS_DIR),
        orchestrator=FixtureOrchestrator(kb, engine, settings),
        research_mode=ResearchMode.OFFLINE,
        runs_db_path=fakes_db_path(settings),
        reports_dir=REPORTS_DIR,
        uses_fakes=True,
    )
