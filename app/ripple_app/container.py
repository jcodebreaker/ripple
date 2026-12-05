from dataclasses import dataclass
from pathlib import Path

from ripple_app.errors import ContainerError
from ripple_contracts.enums import ResearchMode
from ripple_contracts.protocols import FilingSource, KnowledgeBase, Orchestrator
from ripple_contracts.settings import Settings

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]
REPORTS_DIR = REPO_ROOT / "data" / "reports"
EXAMPLE_QUESTIONS = (
    "What if Nvidia's CEO left?",
    "What if Microsoft cut data-center spending by 20%?",
)


@dataclass(frozen=True)
class Container:
    settings: Settings
    kb: KnowledgeBase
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


def build_real_container(settings: Settings) -> Container:
    try:
        from ripple_app.view.viewer import SnapshotViewer
        from ripple_data import open_filing_source, open_kb
        from ripple_engine import create_engine
        from ripple_research import create_orchestrator
    except ImportError as error:
        raise ContainerError(f"A Ripple package is missing: {error.name or error}") from error
    kb = open_kb(settings)
    filings = open_filing_source(settings)
    orchestrator = create_orchestrator(kb, create_engine(), SnapshotViewer(), filings, settings)
    return Container(
        settings=settings,
        kb=kb,
        filings=filings,
        orchestrator=orchestrator,
        research_mode=resolve_mode(settings),
        runs_db_path=settings.db_path,
        reports_dir=REPORTS_DIR,
        uses_fakes=False,
    )
