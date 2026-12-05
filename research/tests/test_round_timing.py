import asyncio
import inspect
from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import AgentRole, ResearchMode, SlotKind
from ripple_contracts.models import Document, EvidenceAdded, RunRequest
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research.agents.extract import DocumentJob, WindowCounter, extract_job
from ripple_research.agents.findings import AnalogueFindings
from ripple_research.agents.runner import AgentTask
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.budget import RunBudget
from ripple_research.concurrency import run_together
from ripple_research.question.parse import parse_question
from ripple_research.question.shock import build_shock
from ripple_research.run.round import RoundState, _analogue_checks, finalize_round
from ripple_research.schemas import ProposedEvent
from ripple_research.state.context import RunContext
from ripple_research.state.documents import DocumentStore
from ripple_research.state.event_log import EventLog
from ripple_research.text.windows import WINDOW_CHARS
from ripple_research.verify.claims import Checked
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import MSFT_QUESTION, FakeClock, research_kb_data

BASE = "https://www.sec.gov/Archives/edgar/data/1/"
FILLER = "Switching revenue grew across regions. " * (WINDOW_CHARS // 30)
REPORT = (
    "Arista Networks annual report.\nMicrosoft is a customer of Arista Networks. "
    + FILLER
    + "Microsoft buys data centre switches from Arista Networks. "
    + FILLER
)
META = (
    "Meta Platforms, Inc. press release, February 1, 2023. Meta Platforms said it will cut its "
    "capital spending plan for the year."
)
type Answer = dict[str, object] | None


class ScriptedBackend:
    def __init__(self, answers: list[Answer]) -> None:
        self.answers = list(answers)

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        answer = self.answers.pop(0)
        if answer is None:
            await asyncio.Event().wait()
        return CallResult(output=request.output_type.model_validate(answer), model="m")

    async def aclose(self) -> None:
        return None


class SlowFilings(FakeFilingSource):
    async def fetch(self, url: str) -> tuple[Document, str]:
        if url.endswith("slow.txt"):
            await asyncio.Event().wait()
        return await super().fetch(url)


def context_for(tmp_path: Path, backend: ScriptedBackend | None = None) -> RunContext:
    texts = {"anet.txt": REPORT, "meta.txt": META, "slow.txt": META}
    for name, text in texts.items():
        (tmp_path / name).write_text(text, "utf-8")
    kb = InMemoryKB(research_kb_data())
    filings = SlowFilings(tmp_path, {BASE + n: n for n in texts})
    clock = FakeClock()
    parsed = parse_question(MSFT_QUESTION, kb.list_entities())
    context = RunContext(
        request=RunRequest(run_id="run_0000000000f1", question=MSFT_QUESTION),
        settings=Settings(),
        kb=kb,
        engine=create_engine(),
        viewer=SnapshotViewer(),
        filings=filings,
        clock=clock,
        log=EventLog("run_0000000000f1", clock),
        mode=ResearchMode.OFFLINE,
        backend=backend,
        budget=RunBudget(1.0),
        documents=DocumentStore(filings, kb),
    )
    shock = build_shock("shk_timing", MSFT_QUESTION, parsed, date(2026, 12, 4))
    context.spec = context.engine.build_spec(shock, kb, context.run_id)
    return context


async def drained(context: RunContext) -> list[EvidenceAdded]:
    context.log.close()
    return [e.event async for e in context.log.drain() if isinstance(e.event, EvidenceAdded)]


async def test_a_cancel_mid_document_keeps_every_announced_claim(tmp_path: Path) -> None:
    slot_id = "edge:msft>anet:supplier:exists"
    claim = {
        "slot_id": slot_id,
        "quote": "Microsoft is a customer of Arista Networks.",
        "value": None,
        "unit": "text",
        "period": None,
        "subject": "Microsoft",
        "object": "Arista Networks",
    }
    context = context_for(tmp_path, ScriptedBackend([{"claims": [claim]}, None]))
    sink: list[Checked] = []
    job = DocumentJob(BASE + "anet.txt", (slot_id,), ())
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await extract_job(context, 1, job, WindowCounter(), sink)
    announced = await drained(context)
    assert [e.evidence.evidence_id for e in announced] == [c.evidence.evidence_id for c in sink]
    assert [c.accepted for c in sink] == [True]
    assert context.kb.evidence([sink[0].evidence.evidence_id])


def proposal(url: str) -> ProposedEvent:
    return ProposedEvent(
        company="Meta Platforms",
        yf_symbol="META",
        event_date=date(2023, 2, 1),
        features=[],
        source_url=url,
        quote="Meta Platforms said it will cut its capital spending plan for the year.",
    )


async def test_analogue_fetches_run_in_the_timed_phase(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    slot = next(s for s in context.working_spec().slots if s.kind == SlotKind.ANALOGUE_SET)
    task = AgentTask(AgentRole.ANALOGUE_RESEARCHER, 1, 0, (slot.slot_id,))
    state = RoundState([task], {slot.slot_id: slot})
    findings = [proposal(BASE + "meta.txt"), proposal(BASE + "slow.txt")]
    state.findings.analogues = AnalogueFindings(findings, "m")
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await run_together(_analogue_checks(context, state))
    assert [record.yf_symbol for record, _ in state.analogues] == ["META"]
    assert not inspect.iscoroutinefunction(finalize_round)
    finalize_round(context, state)
    settled = context.slots()[slot.slot_id]
    assert settled.analogues is not None
    assert state.analogues[0][0].event_id in settled.analogues.event_ids


def test_no_analogue_findings_means_no_checks(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    assert _analogue_checks(context, RoundState([], {})) == []
