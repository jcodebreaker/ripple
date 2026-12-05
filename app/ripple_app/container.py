from dataclasses import dataclass
from pathlib import Path

from ripple_app.errors import ContainerError
from ripple_contracts.enums import ResearchMode
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase, Orchestrator
from ripple_contracts.settings import Settings

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]
FAKE_FILINGS_DIR = PACKAGE_DIR / "fake_filings"
REPORTS_DIR = REPO_ROOT / "data" / "reports"
EXAMPLE_QUESTIONS = (
    "What if Nvidia's CEO left?",
    "What if Microsoft cut data-center spending by 20%?",
)


@dataclass(frozen=True)
class Container:
    settings: Settings
    kb: KnowledgeBase
    engine: Engine
    filings: FilingSource
    orchestrator: Orchestrator
    research_mode: ResearchMode
    runs_db_path: Path
    reports_dir: Path
    uses_fakes: bool


def resolve_mode(settings: Settings) -> ResearchMode:
    if settings.research_mode != "auto":
        return ResearchMode(settings.research_mode)
    try:
        from ripple_research import resolve_research_mode
    except ImportError:
        return ResearchMode.OFFLINE
    return ResearchMode(resolve_research_mode(settings))


def fakes_db_path(settings: Settings) -> Path:
    path = settings.db_path
    return path.with_name(f"{path.stem}_fakes{path.suffix or '.db'}")


def build_fake_container(settings: Settings) -> Container:
    from ripple_app.fixture_orchestrator import FixtureOrchestrator
    from ripple_contracts.testing import FakeEngine, FakeFilingSource, InMemoryKB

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


def build_real_container(settings: Settings) -> Container:
    try:
        from ripple_data import open_filing_source, open_kb
        from ripple_engine import create_engine
        from ripple_research import create_orchestrator
    except ImportError as error:
        raise ContainerError(f"A Ripple package is missing: {error.name or error}") from error
    kb = open_kb(settings)
    filings = open_filing_source(settings)
    engine = create_engine()
    return Container(
        settings=settings,
        kb=kb,
        engine=engine,
        filings=filings,
        orchestrator=create_orchestrator(kb, engine, filings, settings),
        research_mode=resolve_mode(settings),
        runs_db_path=settings.db_path,
        reports_dir=REPORTS_DIR,
        uses_fakes=False,
    )


def build_container(settings: Settings) -> Container:
    if settings.use_fakes:
        return build_fake_container(settings)
    return build_real_container(settings)
