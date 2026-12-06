from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ripple_app.errors import ContainerError
from ripple_contracts.enums import ResearchMode
from ripple_contracts.protocols import FilingSource, KnowledgeBase, Orchestrator
from ripple_contracts.settings import Settings

if TYPE_CHECKING:
    from ripple_research import ProfileServices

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
    profiles: "ProfileServices | None" = None


def utc_now() -> datetime:
    return datetime.now(UTC)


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
        from ripple_data import (
            filing_index,
            judgement_store,
            open_filing_source,
            open_kb,
            profile_store,
        )
        from ripple_engine import create_engine
        from ripple_research import ProfileServices, create_orchestrator
    except ImportError as error:
        raise ContainerError(f"A Ripple package is missing: {error.name or error}") from error
    kb = open_kb(settings)
    filings = open_filing_source(settings)
    store, index = profile_store(kb), filing_index(filings)
    profiles = None
    if store is not None and index is not None:
        profiles = ProfileServices(kb, store, filings, index, utc_now)
    engine = create_engine()
    viewer = SnapshotViewer(engine.registry)
    orchestrator = create_orchestrator(
        kb,
        engine,
        viewer,
        filings,
        settings,
        profiles=profiles,
        judge_applier=engine,
        judgements=judgement_store(kb),
    )
    return Container(
        settings=settings,
        kb=kb,
        filings=filings,
        orchestrator=orchestrator,
        research_mode=resolve_mode(settings),
        runs_db_path=settings.db_path,
        reports_dir=REPORTS_DIR,
        uses_fakes=False,
        profiles=profiles,
    )
