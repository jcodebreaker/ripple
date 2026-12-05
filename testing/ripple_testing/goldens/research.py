from pathlib import Path

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.models import RunEvent, RunRequest, SimDiff, SimSnapshot
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.goldens.core import Json, dump
from ripple_testing.research import FIXTURES, FakeClock, research_kb

GOLDEN_RUN_ID = "run_0000000000b1"


async def offline_run(question: str, kb: InMemoryKB, docs_dir: Path) -> list[RunEvent]:
    settings = Settings(_env_file=None, research_mode="offline", replay_speed=0.0)
    orchestrator = create_orchestrator(
        kb,
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(docs_dir),
        settings.model_copy(update={"docs_dir": docs_dir}),
        clock=FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: False,
    )
    request = RunRequest(run_id=GOLDEN_RUN_ID, question=question)
    return [event async for event in orchestrator.run(request)]


def summary(events: list[RunEvent], kb: InMemoryKB) -> Json:
    snapshots = [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)]
    diffs = [e.event for e in events if isinstance(e.event, SimDiff)]
    entries = kb.ledger_entries(1)
    return {
        "events": [e.event.type for e in events],
        "snapshots": [
            {"stage": s.stage.value, "spec_hash": s.spec_hash, "seed": s.seed, "n_runs": s.n_runs}
            for s in snapshots
        ],
        "diffs": [dump(d) for d in diffs],
        "ledger": [dump(entry) for entry in entries],
        "ledger_nodes": [[node.entity_id for node in entry.nodes] for entry in entries],
    }


async def research_golden(question: str, docs_dir: Path) -> Json:
    kb = research_kb()
    events = await offline_run(question, kb, docs_dir)
    return summary(events, kb)
