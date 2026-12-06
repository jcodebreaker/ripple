from dataclasses import dataclass, field
from datetime import date

from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import Entity, RunRequest, ScenarioSpec, Slot
from ripple_contracts.protocols import (
    Engine,
    FilingSource,
    JudgementApplier,
    JudgementStore,
    KnowledgeBase,
)
from ripple_contracts.settings import Settings
from ripple_research.backends.base import LLMBackend
from ripple_research.backends.budget import RunBudget
from ripple_research.clock import Clock
from ripple_research.roles import ROUND_DEADLINE_S
from ripple_research.search.service import SearchService
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_research.state.queries import QueryLedger
from ripple_research.viewer import Viewer


@dataclass(frozen=True)
class JudgeServices:
    applier: JudgementApplier
    store: JudgementStore


@dataclass
class RunContext:
    request: RunRequest
    settings: Settings
    kb: KnowledgeBase
    engine: Engine
    viewer: Viewer
    filings: FilingSource
    clock: Clock
    log: EventLog
    mode: ResearchMode
    backend: LLMBackend | None
    budget: RunBudget
    documents: DocumentStore | None = None
    search: SearchService | None = None
    ledger: QueryLedger = field(default_factory=QueryLedger)
    started: float = 0.0
    searches: int = 0
    spec: ScenarioSpec | None = None
    entities: dict[str, Entity] = field(default_factory=dict)
    round_deadline_s: float = ROUND_DEADLINE_S
    round_started: float | None = None
    judging: JudgeServices | None = None
    judge_budget: RunBudget | None = None
    opened_on: date | None = None

    @property
    def run_id(self) -> str:
        return self.request.run_id

    def working_spec(self) -> ScenarioSpec:
        if self.spec is None:
            raise RuntimeError("the run has no scenario spec yet")
        return self.spec

    def store(self) -> DocumentStore:
        if self.documents is None:
            raise RuntimeError("the run has no document store yet")
        return self.documents

    def slots(self) -> dict[str, Slot]:
        return {s.slot_id: s for s in self.working_spec().slots}

    def entity(self, entity_id: str) -> Entity:
        if entity_id not in self.entities:
            self.entities[entity_id] = self.kb.get_entity(entity_id)
        return self.entities[entity_id]

    def measured_usd(self) -> float:
        judge = self.judge_budget.measured_usd if self.judge_budget is not None else 0.0
        return self.budget.measured_usd + judge

    def run_day(self) -> date:
        return self.opened_on or self.clock.now().date()

    def round_remaining_s(self) -> float | None:
        if self.round_started is None:
            return None
        return max(0.0, self.round_deadline_s - (self.clock.monotonic() - self.round_started))

    async def close_backend(self) -> None:
        try:
            if self.backend is not None:
                await self.backend.aclose()
        finally:
            if self.search is not None:
                await self.search.aclose()
