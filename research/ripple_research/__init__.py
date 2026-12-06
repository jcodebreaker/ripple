from pathlib import Path

from ripple_contracts.protocols import (
    Engine,
    FilingSource,
    JudgementApplier,
    JudgementStore,
    KnowledgeBase,
    Orchestrator,
    SearchProvider,
)
from ripple_contracts.settings import Settings
from ripple_research.backends.fixtures import default_fixture_root
from ripple_research.clock import Clock, SystemClock
from ripple_research.profile import ProfileServices
from ripple_research.run.judging import judge_services
from ripple_research.run.mode import (
    CredentialProbe,
    anthropic_credentials_present,
    resolve_research_mode,
)
from ripple_research.run.orchestrator import ResearchOrchestrator, Services
from ripple_research.run.setup import ClientFactory, SetupConfig, default_client
from ripple_research.search.service import SearchFactory, choose_providers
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
    search: SearchFactory | None = None,
    profiles: ProfileServices | None = None,
    judge_applier: JudgementApplier | None = None,
    judgements: JudgementStore | None = None,
) -> Orchestrator:
    def providers() -> list[SearchProvider]:
        return choose_providers(settings, credentials, client_factory)

    setup = SetupConfig(
        fixture_root=fixture_root or default_fixture_root(),
        replay_speed=settings.replay_speed,
        record_dir=settings.record_fixture_dir,
        credentials=credentials,
        client_factory=client_factory,
        clock=clock or SystemClock(),
        search=search or providers,
    )
    judging = judge_services(engine, kb, judge_applier, judgements)
    return ResearchOrchestrator(
        Services(kb, engine, viewer, filings, settings, setup, profiles, judging)
    )


__all__ = [
    "ProfileServices",
    "ResearchOrchestrator",
    "Viewer",
    "create_orchestrator",
    "resolve_research_mode",
]
