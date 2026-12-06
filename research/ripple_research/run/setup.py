from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import anthropic

from ripple_contracts.models import Shock
from ripple_contracts.protocols import FilingSource
from ripple_research.backends.base import LLMBackend
from ripple_research.backends.fixtures import FixtureFilingSource, find_scenario, load_manifest
from ripple_research.backends.live import LiveBackend
from ripple_research.backends.record import FixtureRecorder, RecordingBackend, RecordingFilingSource
from ripple_research.backends.replay import ReplayBackend
from ripple_research.clock import Clock
from ripple_research.run.mode import CredentialProbe
from ripple_research.search.service import SearchFactory

type ClientFactory = Callable[[], anthropic.AsyncAnthropic]


def default_client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(max_retries=2)


@dataclass(frozen=True)
class ResearchSetup:
    backend: LLMBackend | None
    filings: FilingSource
    recorder: FixtureRecorder | None = None


@dataclass(frozen=True)
class SetupConfig:
    fixture_root: Path
    replay_speed: float
    record_dir: Path | None
    credentials: CredentialProbe
    client_factory: ClientFactory
    clock: Clock
    search: SearchFactory = list


def offline_setup(config: SetupConfig, shock: Shock, filings: FilingSource) -> ResearchSetup:
    directory = find_scenario(config.fixture_root, shock.shock_class, shock.target_id)
    if directory is None:
        return ResearchSetup(None, filings)
    manifest = load_manifest(directory)
    backend = ReplayBackend(manifest, config.replay_speed, config.clock)
    return ResearchSetup(backend, FixtureFilingSource(directory, manifest, config.clock))


def live_setup(config: SetupConfig, filings: FilingSource, run_id: str) -> ResearchSetup:
    if not config.credentials():
        return ResearchSetup(None, filings)
    backend: LLMBackend = LiveBackend(config.client_factory(), config.clock, run_id)
    if config.record_dir is None:
        return ResearchSetup(backend, filings)
    recorder = FixtureRecorder()
    return ResearchSetup(
        RecordingBackend(backend, recorder, config.clock),
        RecordingFilingSource(filings, recorder),
        recorder,
    )
