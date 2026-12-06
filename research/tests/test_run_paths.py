import json
from pathlib import Path

import pytest

from ripple_contracts.enums import (
    JudgementFlag,
    ResearchMode,
    ShockClass,
    SlotKind,
    SlotStatus,
    Stage,
)
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
    Edge,
    JudgementAdded,
    RunDone,
    RunError,
    RunEvent,
    RunRequest,
    ScenarioSpec,
    SimDiff,
    SimSnapshot,
)
from ripple_contracts.results import SimResult
from ripple_contracts.settings import Settings
from ripple_engine import SHIPPED_REGISTRY, MonteCarloEngine, Registry, create_engine
from ripple_research import create_orchestrator
from ripple_research.backends.budget import RunBudget
from ripple_research.run.fork import parent_result
from ripple_research.run.judging import is_judged
from ripple_research.run.simulate import RESEARCH_SKIPPED
from ripple_research.run.specs import rehash
from ripple_research.state.context import RunContext
from ripple_research.state.event_log import EventLog
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.research import (
    FIXTURES,
    MSFT_QUESTION,
    NVDA_QUESTION,
    FakeClock,
    RecordingViewer,
    Runner,
    make_viewer,
    research_kb,
    research_kb_data,
    run_request,
    run_with,
)

RESEARCH_KINDS = {
    SlotKind.EDGE_EXPOSURE,
    SlotKind.EDGE_EXISTS,
    SlotKind.EDGE_SIGN,
    SlotKind.PRICED_IN,
    SlotKind.ANALOGUE_SET,
    SlotKind.PLAYER_POLICY,
}


async def test_unknown_fixture_takes_the_no_research_path(run_question: Runner) -> None:
    events = await run_question("What if AMD's CEO left?")
    kinds = [e.event.type for e in events]
    assert kinds == [
        "run.started",
        "shock.parsed",
        "sim.snapshot",
        "slot.status",
        "agent.status",
        "judgement.added",
        "sim.snapshot",
        "sim.diff",
        "run.done",
    ]
    judged = events[5].event
    assert isinstance(judged, JudgementAdded)
    assert judged.flags == [JudgementFlag.NO_RECORDING]
    final = events[6].event
    assert isinstance(final, SimSnapshot)
    assert final.snapshot.stage == Stage.FINAL
    assert RESEARCH_SKIPPED in final.snapshot.meta.flags


async def test_unsupported_questions_stop_at_the_error(run_question: Runner) -> None:
    for question in ("What if oil hits $120?", "What if the CEO of a small bakery left?"):
        events = await run_question(question)
        assert [e.event.type for e in events] == ["run.started", "run.error"]
        error = events[-1].event
        assert isinstance(error, RunError)
        assert error.code == "unsupported_question"
        assert not error.recoverable


@pytest.mark.parametrize(
    ("question", "overrides"),
    [
        (NVDA_QUESTION, {"onset": "planned", "successor": "outsider"}),
        (MSFT_QUESTION, {"magnitude": "0.30"}),
    ],
)
async def test_forked_run_reuses_research(
    tmp_path: Path, offline_settings: Settings, question: str, overrides: dict[str, str]
) -> None:
    kb = research_kb()
    await run_with(kb, RecordingViewer(), offline_settings, tmp_path, question, "run_00000000000a")
    parent = kb.load_spec("run_00000000000a")
    viewer = RecordingViewer()
    request = RunRequest(
        run_id="run_00000000000b",
        question=question,
        parent_run_id="run_00000000000a",
        assumption_overrides=overrides,
    )
    events = await run_request(kb, viewer, offline_settings, tmp_path, request)
    assert [e.event.type for e in events] == [
        "run.started",
        "shock.parsed",
        "agent.status",
        "judgement.added",
        "sim.snapshot",
        "sim.diff",
        "run.done",
    ]
    parent_final = kb.load_snapshot("run_00000000000a")
    diff = events[5].event
    assert isinstance(diff, SimDiff)
    assert diff.from_version == parent_final.version
    assert diff.to_version == 0
    assert viewer.diffs == [
        (parent_final.spec_hash, kb.load_snapshot("run_00000000000b").spec_hash)
    ]
    child = kb.load_spec("run_00000000000b")
    assert child.pipeline_version == parent.pipeline_version == JUDGED_PIPELINE_VERSION
    source = next(
        spec
        for v in range(parent.spec_version, -1, -1)
        if not is_judged(spec := kb.load_spec("run_00000000000a", v))
    )
    judged = {s.slot_id for s in child.slots if s.owner == "link_judge"}
    research = [s for s in source.slots if s.kind in RESEARCH_KINDS and s.slot_id not in judged]
    found = [s for s in child.slots if s.kind in RESEARCH_KINDS and s.slot_id not in judged]
    assert found == research
    for key, value in overrides.items():
        assert next(a.value for a in child.shock.assumptions if a.key == key) == value


async def test_fork_with_a_bad_override_fails(run_question: Runner) -> None:
    kb = InMemoryKB()
    await run_question(NVDA_QUESTION, kb=kb)
    events = await run_question(
        NVDA_QUESTION,
        kb=kb,
        run_id="run_00000000000c",
        parent_run_id="run_00000000000a",
        overrides={"onset": "never"},
    )
    error = events[-1].event
    assert isinstance(error, RunError)
    assert not error.recoverable


async def test_cost_cap_stops_research_and_finishes(
    run_question: Runner, offline_settings: Settings
) -> None:
    capped = offline_settings.model_copy(update={"cost_cap_usd": 0.0})
    events = await run_question(NVDA_QUESTION, settings=capped)
    kinds = [e.event.type for e in events]
    errors = [e.event for e in events if isinstance(e.event, RunError)]
    assert errors[0].code == "cost_cap_reached"
    assert errors[0].recoverable
    assert "evidence.added" not in kinds
    assert kinds[-1] == "run.done"
    assert isinstance(events[-1].event, RunDone)


async def test_missing_fixture_key_is_a_recoverable_agent_error(
    run_question: Runner, tmp_path: Path, offline_settings: Settings
) -> None:
    target = tmp_path / "fixtures"
    source = FIXTURES / "nvda_ceo_departure"
    (target / "nvda_ceo_departure" / "docs").mkdir(parents=True)
    manifest = json.loads((source / "manifest.json").read_text("utf-8"))
    manifest["calls"] = [c for c in manifest["calls"] if c["key"] != "link_researcher:1:1"]
    (target / "nvda_ceo_departure" / "manifest.json").write_text(json.dumps(manifest), "utf-8")
    for doc in (source / "docs").iterdir():
        (target / "nvda_ceo_departure" / "docs" / doc.name).write_bytes(doc.read_bytes())
    orchestrator = create_orchestrator(
        InMemoryKB(),
        create_engine(),
        make_viewer(),
        FakeFilingSource(tmp_path),
        offline_settings,
        clock=FakeClock(),
        fixture_root=target,
        credentials=lambda: False,
    )
    request = RunRequest(run_id="run_00000000000d", question=NVDA_QUESTION)
    events = [e async for e in orchestrator.run(request)]
    errors = [e.event for e in events if isinstance(e.event, RunError)]
    assert errors[0].code == "fixture_key_missing"
    assert "link_researcher:1:1" in errors[0].message
    assert errors[0].recoverable
    assert events[-1].event.type == "run.done"


async def test_fork_finds_the_spec_behind_the_parent_snapshot(
    tmp_path: Path, offline_settings: Settings
) -> None:
    kb = research_kb()
    await run_with(
        kb, RecordingViewer(), offline_settings, tmp_path, NVDA_QUESTION, "run_00000000000a"
    )
    final = kb.load_snapshot("run_00000000000a")
    latest = kb.load_spec("run_00000000000a")
    newer = rehash(
        latest.model_copy(
            update={"spec_version": latest.spec_version + 1, "slots": latest.slots[1:]}
        )
    )
    kb.save_spec(newer)
    context = RunContext(
        request=RunRequest(run_id="run_00000000000b", question=NVDA_QUESTION),
        settings=offline_settings,
        kb=kb,
        engine=create_engine(),
        viewer=RecordingViewer(),
        filings=FakeFilingSource(tmp_path),
        clock=FakeClock(),
        log=EventLog("run_00000000000b", FakeClock()),
        mode=ResearchMode.OFFLINE,
        backend=None,
        budget=RunBudget(1.0),
    )
    found = parent_result(context, "run_00000000000a", newer)
    assert found is not None
    assert found.spec.input_hash == final.spec_hash
    assert found.spec.spec_version < newer.spec_version
    kb.save_spec(newer.model_copy(update={"run_id": "run_00000000000c"}))
    assert parent_result(context, "run_00000000000c", newer) is None
    stranger = newer.model_copy(update={"input_hash": "0" * 64, "spec_version": 1})
    assert parent_result(context, "run_00000000000a", stranger) is None


class BrokenEngine(MonteCarloEngine):
    def simulate(self, spec: ScenarioSpec, stage: Stage, n_runs: int) -> SimResult:
        raise RuntimeError("engine bug")


async def test_internal_errors_are_reported_then_raised(
    tmp_path: Path, offline_settings: Settings
) -> None:
    orchestrator = create_orchestrator(
        research_kb(),
        BrokenEngine(),
        make_viewer(),
        FakeFilingSource(tmp_path),
        offline_settings,
        clock=FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: False,
    )
    seen: list[RunEvent] = []
    request = RunRequest(run_id="run_0000000000c2", question=NVDA_QUESTION)

    async def consume() -> None:
        async for event in orchestrator.run(request):
            seen.append(event)

    with pytest.raises(RuntimeError, match="engine bug"):
        await consume()
    last = seen[-1].event
    assert isinstance(last, RunError)
    assert (last.code, last.recoverable) == ("internal_error", False)


class RefusingKB(InMemoryKB):
    def upsert_edge(self, edge: Edge) -> Edge:
        raise ValidationFailed("the edge store refused the write")


async def test_ripple_errors_during_research_are_recoverable(
    tmp_path: Path, offline_settings: Settings
) -> None:
    kb = RefusingKB(research_kb_data())
    events = await run_with(
        kb, make_viewer(), offline_settings, tmp_path, NVDA_QUESTION, "run_0000000000c3"
    )
    errors = [(e.event.code, e.event.recoverable) for e in events if isinstance(e.event, RunError)]
    assert len(errors) > 1
    assert set(errors) == {("validation_failed", True)}
    assert events[-1].event.type == "run.done"
    final = [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)][-1]
    assert final.stage == Stage.FINAL
    saved = kb.load_spec("run_0000000000c3")
    assert (saved.spec_id, saved.input_hash) == (final.spec_id, final.spec_hash)
    assert rehash(saved).input_hash == saved.input_hash
    assert all(s.status != SlotStatus.RESEARCHING for s in saved.slots)


def cut_only_registry() -> Registry:
    cut = SHIPPED_REGISTRY.template(ShockClass.CUSTOMER_SPEND_CUT)
    words = SHIPPED_REGISTRY.words()
    wording = words.model_copy(update={"templates": {cut.id: words.templates[cut.id]}})
    return Registry(
        link_kinds=SHIPPED_REGISTRY.link_kinds,
        templates=(cut,),
        hops=SHIPPED_REGISTRY.hops,
        wording=wording,
    )


async def test_a_viewer_without_wording_for_the_shock_ends_the_run_with_an_error(
    tmp_path: Path, offline_settings: Settings
) -> None:
    viewer = make_viewer(cut_only_registry())
    events = await run_with(
        research_kb(), viewer, offline_settings, tmp_path, NVDA_QUESTION, "run_0000000000c8"
    )
    last = events[-1].event
    assert isinstance(last, RunError)
    assert (last.code, last.recoverable) == ("validation_failed", False)
    assert ShockClass.KEY_PERSON_DEPARTURE in last.message
