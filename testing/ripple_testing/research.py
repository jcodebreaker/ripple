import asyncio
from collections.abc import Awaitable, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Protocol

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import Calendar, RoleClass
from ripple_contracts.models import (
    DiffItem,
    Entity,
    FilingMeta,
    RunEvent,
    RunRequest,
    ScenarioSpec,
    Snapshot,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_engine import SHIPPED_REGISTRY, Registry, create_engine
from ripple_research import RoundSteps, Viewer, create_orchestrator
from ripple_research.backends.fixtures import default_fixture_root
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.mini_kb import MiniKBData, load_mini_kb

FIXTURES = default_fixture_root()
NVDA_QUESTION = "What if Nvidia's CEO left?"
MSFT_QUESTION = "What if Microsoft cut data-center spending by 20%?"
ANALOGUE_COMPANIES = (
    ("mrvl", "Marvell Technology, Inc.", "Marvell", "MRVL", "0001835632", "Marvell Technology"),
    ("intc", "Intel Corporation", "Intel", "INTC", "0000050863", "Intel Corp"),
    ("qcom", "QUALCOMM Incorporated", "Qualcomm", "QCOM", "0000804328", "QUALCOMM"),
)

FILER_CIKS = {
    "amd": "0000002488",
    "anet": "0001596532",
    "meta": "0001326801",
    "msft": "0000789019",
    "nvda": "0001045810",
    "smci": "0001375365",
    "tsmc": "0001046179",
}

SEED_ALIASES = {"msft": ("Microsoft Azure",)}


def analogue_entity(row: tuple[str, str, str, str, str, str]) -> Entity:
    entity_id, name, short_name, ticker, cik, alias = row
    return Entity(
        entity_id=entity_id,
        name=name,
        short_name=short_name,
        ticker=ticker,
        yf_symbol=ticker,
        country="US",
        calendar=Calendar.US,
        currency="USD",
        role="Designs chips",
        role_class=RoleClass.CHIP_DESIGNER,
        is_hub=False,
        cik=cik,
        aliases=[alias],
    )


def annual_meta(
    cik: str | None,
    period: date | None = date(2025, 12, 31),
    form: str = "10-K",
    document_type: str | None = None,
    url: str = "https://www.sec.gov/Archives/edgar/data/1/2/x.htm",
    accepted_at: datetime | None = None,
) -> FilingMeta:
    return FilingMeta(
        url=url,
        form_type=form,
        document_type=document_type or form,
        registrant_cik=cik or "",
        registrant_name="Registrant",
        filed=date(2026, 2, 17),
        accepted_at=accepted_at,
        period_of_report=period,
    )


def research_kb_data() -> MiniKBData:
    data = load_mini_kb()
    extra = [analogue_entity(row) for row in ANALOGUE_COMPANIES]
    known = [
        e.model_copy(
            update={
                "cik": FILER_CIKS.get(e.entity_id, e.cik),
                "aliases": [*e.aliases, *SEED_ALIASES.get(e.entity_id, ())],
            }
        )
        for e in data.entities
    ]
    return data.model_copy(update={"entities": [*known, *extra]})


def research_kb() -> InMemoryKB:
    return InMemoryKB(research_kb_data())


class Runner(Protocol):
    def __call__(
        self,
        question: str,
        kb: KnowledgeBase | None = None,
        settings: Settings | None = None,
        run_id: str = "run_00000000000a",
        parent_run_id: str | None = None,
        overrides: Mapping[str, str] | None = None,
    ) -> Awaitable[list[RunEvent]]: ...


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.elapsed = 0.0
        self.start = start or datetime(2026, 12, 4, 14, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.elapsed)

    def monotonic(self) -> float:
        return self.elapsed

    def advance(self, seconds: float) -> None:
        self.elapsed += seconds

    async def sleep(self, seconds: float) -> None:
        self.elapsed += max(0.0, seconds)
        await asyncio.sleep(0)


def make_viewer(registry: Registry = SHIPPED_REGISTRY) -> Viewer:
    return SnapshotViewer(registry)


class RecordingViewer(SnapshotViewer):
    def __init__(self) -> None:
        super().__init__()
        self.diffs: list[tuple[str, str]] = []

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]:
        self.diffs.append((previous_spec.input_hash, current_spec.input_hash))
        return super().diff(previous_spec, previous, current_spec, current)


async def run_request(
    kb: KnowledgeBase,
    viewer: Viewer,
    settings: Settings,
    directory: Path,
    request: RunRequest,
    clock: FakeClock | None = None,
    steps: RoundSteps | None = None,
) -> list[RunEvent]:
    orchestrator = create_orchestrator(
        kb,
        create_engine(),
        viewer,
        FakeFilingSource(directory),
        settings,
        clock=clock or FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: False,
        round_steps=steps,
    )
    return [event async for event in orchestrator.run(request)]


async def run_with(
    kb: KnowledgeBase,
    viewer: Viewer,
    settings: Settings,
    directory: Path,
    question: str,
    run_id: str,
    steps: RoundSteps | None = None,
) -> list[RunEvent]:
    request = RunRequest(run_id=run_id, question=question)
    return await run_request(kb, viewer, settings, directory, request, steps=steps)
