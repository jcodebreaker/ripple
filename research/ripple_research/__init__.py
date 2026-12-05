from pathlib import Path

from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase, Orchestrator
from ripple_contracts.settings import Settings
from ripple_research.clock import Clock, SystemClock
from ripple_research.fixtures import default_fixture_root
from ripple_research.mode import (
    CredentialProbe,
    anthropic_credentials_present,
    resolve_research_mode,
)
from ripple_research.orchestrator import ResearchOrchestrator, Services
from ripple_research.setup import ClientFactory, SetupConfig, default_client
from ripple_research.viewer import Viewer


def create_orchestrator(
    kb: KnowledgeBase,
    engine: Engine,
    viewer: Viewer,
    filings: FilingSource,
    settings: Settings,
    *,
    clock: Clock | None = None,
    fixture_root: Path | None = None,
    credentials: CredentialProbe = anthropic_credentials_present,
    client_factory: ClientFactory = default_client,
) -> Orchestrator:
    setup = SetupConfig(
        fixture_root=fixture_root or default_fixture_root(),
        replay_speed=settings.replay_speed,
        record_dir=settings.record_fixture_dir,
        credentials=credentials,
        client_factory=client_factory,
        clock=clock or SystemClock(),
    )
    return ResearchOrchestrator(Services(kb, engine, viewer, filings, settings, setup))


__all__ = ["ResearchOrchestrator", "Viewer", "create_orchestrator", "resolve_research_mode"]
