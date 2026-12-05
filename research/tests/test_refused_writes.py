from collections.abc import Collection, Mapping
from datetime import date
from pathlib import Path

import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.dists import Bernoulli, BernoulliParams
from ripple_contracts.enums import DistKind, ResearchMode, SlotStatus
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import Edge, EdgeUpdated, Evidence, RunError, RunRequest, Slot
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research.backends.budget import RunBudget
from ripple_research.errors import AgentFailedError
from ripple_research.question.parse import parse_question
from ripple_research.question.shock import build_shock
from ripple_research.run import round as research_round
from ripple_research.run.round import RoundState, finalize_round
from ripple_research.slots.edges import refresh_edge_slots
from ripple_research.state.context import RunContext
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import NVDA_QUESTION, FakeClock, research_kb_data, run_with

REFUSED = "nvda>tsmc:supplier"
RIVAL = "nvda>amd:rival"
type Merged = tuple[dict[str, Slot | None], dict[str, list[Evidence]]]


class SelectiveKB(InMemoryKB):
    def __init__(self, refused: Collection[str]) -> None:
        super().__init__(research_kb_data())
        self.refused = set(refused)

    def upsert_edge(self, edge: Edge) -> Edge:
        if edge.edge_id in self.refused:
            raise ValidationFailed(f"the edge store refused {edge.edge_id}")
        return super().upsert_edge(edge)


def stored_edge(kb: InMemoryKB, edge: Edge) -> Edge:
    return next(
        e for e in kb.edges_between([edge.src_id, edge.dst_id]) if e.edge_id == edge.edge_id
    )


def run_errors(events: list[object]) -> list[tuple[str, str]]:
    return [(e.code, e.message) for e in events if isinstance(e, RunError)]


async def test_mixed_writes_keep_the_spec_in_step_with_the_knowledge_base(
    tmp_path: Path, offline_settings: Settings
) -> None:
    kb = SelectiveKB({REFUSED})
    original = {
        e.edge_id: e for e in InMemoryKB(research_kb_data()).edges_between(["nvda", "tsmc"])
    }
    events = await run_with(
        kb, SnapshotViewer(), offline_settings, tmp_path, NVDA_QUESTION, "run_0000000000c5"
    )
    updated = {e.event.edge.edge_id for e in events if isinstance(e.event, EdgeUpdated)}
    errors = run_errors([e.event for e in events])
    assert errors
    assert all(code == "validation_failed" and REFUSED in m for code, m in errors)
    assert REFUSED not in updated
    assert "nvda>mu:supplier" in updated
    saved = kb.load_spec("run_0000000000c5")
    assert all(stored_edge(kb, e) == e for e in saved.edges)
    assert stored_edge(kb, original[REFUSED]) == original[REFUSED]
    assert refresh_edge_slots(saved.slots, saved.edges, saved.shock.as_of) == saved.slots
    slots = {s.slot_id: s for s in saved.slots}
    assert slots[f"edge:{REFUSED}:exists"].status != SlotStatus.FILLED
    assert slots["edge:nvda>mu:supplier:exists"].status == SlotStatus.FILLED


def context_for(tmp_path: Path, kb: InMemoryKB) -> RunContext:
    filings = FakeFilingSource(tmp_path)
    clock = FakeClock()
    context = RunContext(
        request=RunRequest(run_id="run_0000000000c6", question=NVDA_QUESTION),
        settings=Settings(),
        kb=kb,
        engine=create_engine(),
        viewer=SnapshotViewer(),
        filings=filings,
        clock=clock,
        log=EventLog("run_0000000000c6", clock),
        mode=ResearchMode.OFFLINE,
        backend=None,
        budget=RunBudget(1.0),
        documents=DocumentStore(filings, kb),
    )
    parsed = parse_question(NVDA_QUESTION, kb.list_entities())
    shock = build_shock("shk_refused", NVDA_QUESTION, parsed, date(2026, 12, 4))
    context.spec = context.engine.build_spec(shock, kb, context.run_id)
    return context


def filled(context: RunContext, slot_id: str, p: float) -> Slot:
    dist = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=p))
    return context.slots()[slot_id].model_copy(update={"status": SlotStatus.FILLED, "dist": dist})


def merging(monkeypatch: pytest.MonkeyPatch, merged: Mapping[str, Slot]) -> None:
    def merge(context: RunContext, state: RoundState) -> Merged:
        return dict(merged), {}

    monkeypatch.setattr(research_round, "_merge_claims", merge)


async def logged(context: RunContext) -> list[object]:
    context.log.close()
    return [e.event async for e in context.log.drain()]


async def test_a_refused_slot_returns_to_its_filled_pre_round_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = context_for(tmp_path, SelectiveKB({REFUSED}))
    slot_id = f"edge:{REFUSED}:exists"
    before = filled(context, slot_id, 0.7)
    spec = context.working_spec()
    slots = [before if s.slot_id == slot_id else s for s in spec.slots]
    context.spec = spec.model_copy(update={"slots": slots})
    merging(monkeypatch, {slot_id: filled(context, slot_id, 0.95)})
    finalize_round(context, RoundState([], {}, complete=True, start=context.slots()))
    assert context.slots()[slot_id] == before
    assert [code for code, _ in run_errors(await logged(context))] == ["validation_failed"]


async def test_sign_slots_on_a_refused_edge_are_left_as_merged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = context_for(tmp_path, SelectiveKB({RIVAL}))
    exists, sign = f"edge:{RIVAL}:exists", f"edge:{RIVAL}:sign"
    start = context.slots()
    merged = {exists: filled(context, exists, 0.95), sign: filled(context, sign, 0.2)}
    merging(monkeypatch, merged)
    finalize_round(context, RoundState([], {}, complete=True, start=start))
    after = context.slots()
    assert after[exists] == start[exists]
    assert after[sign] == merged[sign]
    assert len(run_errors(await logged(context))) == 1


async def test_a_research_error_and_a_refusal_are_both_reported(
    tmp_path: Path, offline_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    research = research_round._research

    async def failing(context: RunContext, round_no: int, state: RoundState) -> None:
        await research(context, round_no, state)
        raise AgentFailedError("the link researcher gave up")

    monkeypatch.setattr(research_round, "_research", failing)
    kb = SelectiveKB({REFUSED})
    events = await run_with(
        kb, SnapshotViewer(), offline_settings, tmp_path, NVDA_QUESTION, "run_0000000000c7"
    )
    errors = run_errors([e.event for e in events])
    assert [code for code, _ in errors] == ["validation_failed", "agent_failed"]
    assert REFUSED in errors[0][1]
    assert errors[1][1] == "the link researcher gave up"
    assert events[-1].event.type == "run.done"
