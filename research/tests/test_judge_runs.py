import re
from pathlib import Path

import pytest

import ripple_research.run.judging as judging
import ripple_research.run.orchestrator as orchestrator
from ripple_contracts.enums import JudgementFlag, ResearchMode, SlotKind, SlotStatus
from ripple_contracts.judgement import JudgementSet, pack_hash
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
    AgentStatus,
    JudgementAdded,
    RunError,
    RunEvent,
    RunRequest,
    ScenarioSpec,
    SimSnapshot,
    Snapshot,
)
from ripple_contracts.protocols import JudgementApplier
from ripple_contracts.settings import Settings
from ripple_engine import JudgementMismatchError, create_engine
from ripple_research import RoundSteps, create_orchestrator
from ripple_research.backends.budget import RunBudget
from ripple_research.judge.pack import hypothetical_input
from ripple_research.judge.runner import JudgeOutcome
from ripple_research.run.judging import is_judged
from ripple_research.run.round import research_round
from ripple_research.run.specs import commit_spec
from ripple_research.slots.edges import refresh_edge_slots
from ripple_research.state.context import JudgeServices, RunContext
from ripple_research.state.event_log import EventLog
from ripple_testing import FakeFilingSource, InMemoryKB, make_spec
from ripple_testing.fake_judgement import fake_judgement_set, fake_pack
from ripple_testing.judging import FakeApplier
from ripple_testing.research import (
    FIXTURES,
    MSFT_QUESTION,
    NVDA_QUESTION,
    FakeClock,
    make_viewer,
    research_kb,
)

RUN_ID = "run_00000000000a"
FORK_ID = "run_00000000000b"
JUDGE = "link_judge"
DIGIT = re.compile(r"\d")


async def run(
    question: str,
    kb: InMemoryKB,
    settings: Settings,
    tmp_path: Path,
    run_id: str = RUN_ID,
    overrides: dict[str, str] | None = None,
    applier: JudgementApplier | None = None,
) -> list[RunEvent]:
    orchestrator = create_orchestrator(
        kb,
        create_engine(),
        make_viewer(),
        FakeFilingSource(tmp_path),
        settings,
        clock=FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: False,
        judge_applier=applier,
    )
    request = RunRequest(
        run_id=run_id,
        question=question,
        parent_run_id=RUN_ID if overrides is not None else None,
        assumption_overrides=overrides or {},
    )
    return [e async for e in orchestrator.run(request)]


def judged(events: list[RunEvent]) -> JudgementAdded:
    found = [e.event for e in events if isinstance(e.event, JudgementAdded)]
    assert len(found) == 1
    return found[0]


def final(events: list[RunEvent]) -> Snapshot:
    return [e.event.snapshot for e in events if isinstance(e.event, SimSnapshot)][-1]


def link_flags(event: JudgementAdded) -> dict[str, set[JudgementFlag]]:
    return {link.judgement.edge_id: set(link.flags) for link in event.links if link.flags}


def judge_slots(spec: ScenarioSpec) -> dict[str, SlotKind]:
    return {s.slot_id: s.kind for s in spec.slots if s.owner == JUDGE}


def cited(snapshot: Snapshot) -> set[str]:
    return {str(d.slot_id) for n in snapshot.nodes for d in n.drivers if d.slot_id is not None}


@pytest.mark.parametrize(
    ("question", "flags", "theme"),
    [
        (
            NVDA_QUESTION,
            {
                "nvda>avgo:rival": {JudgementFlag.FLIP_UNGROUNDED},
                "nvda>smci:customer": {JudgementFlag.SAMPLES_DISAGREE},
            },
            False,
        ),
        (
            MSFT_QUESTION,
            {
                "msft>anet:supplier": {JudgementFlag.AMPLIFICATION_UNGROUNDED},
                "msft>vrt:supplier": {JudgementFlag.SAMPLES_DISAGREE},
            },
            True,
        ),
    ],
    ids=["nvda", "msft"],
)
async def test_offline_runs_judge_and_simulate_the_judged_spec(
    question: str,
    flags: dict[str, set[JudgementFlag]],
    theme: bool,
    offline_settings: Settings,
    tmp_path: Path,
) -> None:
    kb = research_kb()
    events = await run(question, kb, offline_settings, tmp_path)
    event = judged(events)
    assert link_flags(event) == flags
    assert event.flags == []
    position = next(i for i, e in enumerate(events) if isinstance(e.event, JudgementAdded))
    snapshots = [i for i, e in enumerate(events) if isinstance(e.event, SimSnapshot)]
    assert snapshots[0] < position < snapshots[-1]
    spec = kb.load_spec(RUN_ID)
    assert spec.pipeline_version == JUDGED_PIPELINE_VERSION
    slots = judge_slots(spec)
    assert SlotKind.EDGE_GAIN in slots.values()
    assert ("theme:gain" in slots) is theme
    assert all(s.label and not DIGIT.search(s.label) for s in spec.slots if s.owner == JUDGE)
    shown = final(events)
    assert shown.spec_hash == spec.input_hash
    assert shown.pipeline_version == JUDGED_PIPELINE_VERSION
    assert ("theme:gain" in cited(shown)) is theme
    assert kb.ledger_entries(1)[0].model_ids[JUDGE] == "claude-opus-5-5"
    stored = kb.judgement_set_for_spec(spec.input_hash)
    assert stored is not None
    assert stored.key == event.judgement_set_key


async def test_the_same_question_on_the_same_day_reuses_the_judgement(
    offline_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb = research_kb()
    first = await run(MSFT_QUESTION, kb, offline_settings, tmp_path)

    async def no_calls(*args: object, **kwargs: object) -> JudgeOutcome:
        raise AssertionError("the judge was called again")

    monkeypatch.setattr(judging, "judge", no_calls)
    second = await run(MSFT_QUESTION, kb, offline_settings, tmp_path, FORK_ID)
    cached = judged(second)
    assert JudgementFlag.CACHED in cached.flags
    assert cached.judgement_set_key == judged(first).judgement_set_key
    assert cached.links == judged(first).links
    assert kb.load_spec(RUN_ID).input_hash == kb.load_spec(FORK_ID).input_hash
    assert final(first).nodes == final(second).nodes


async def test_a_cap_below_the_reserve_skips_the_judge_and_says_so(
    offline_settings: Settings, tmp_path: Path
) -> None:
    settings = offline_settings.model_copy(update={"cost_cap_usd": 1.0})
    kb = research_kb()
    events = await run(NVDA_QUESTION, kb, settings, tmp_path)
    errors = [e.event for e in events if isinstance(e.event, RunError)]
    assert [(e.code, e.recoverable) for e in errors] == [("judge_budget", True)]
    event = judged(events)
    assert event.flags == [JudgementFlag.JUDGE_BUDGET]
    assert all(link.flags == [JudgementFlag.JUDGE_BUDGET] for link in event.links)
    assert not is_judged(kb.load_spec(RUN_ID))


@pytest.mark.parametrize(
    ("overrides", "reused"), [({"magnitude": "0.30"}, False), ({}, True)], ids=["new", "same"]
)
async def test_a_fork_judges_its_own_unjudged_spec_once(
    offline_settings: Settings, tmp_path: Path, overrides: dict[str, str], reused: bool
) -> None:
    kb = research_kb()
    parent = judged(await run(MSFT_QUESTION, kb, offline_settings, tmp_path))
    events = await run(MSFT_QUESTION, kb, offline_settings, tmp_path, FORK_ID, overrides)
    shown = judged(events)
    assert (JudgementFlag.FROM_PARENT_RUN in shown.flags) is reused
    assert (JudgementFlag.CACHED in shown.flags) is reused
    assert (shown.judgement_set_key == parent.judgement_set_key) is reused
    child = kb.load_spec(FORK_ID)
    assert child.pipeline_version == JUDGED_PIPELINE_VERSION
    assert judge_slots(child) == judge_slots(kb.load_spec(RUN_ID))
    assert not [e for e in events if isinstance(e.event, RunError)]


class Refusing:
    def apply_judgements(self, spec: ScenarioSpec, judgement_set: JudgementSet) -> ScenarioSpec:
        raise JudgementMismatchError("judgement map jmap-0 is not this engine's jmap-1")


async def test_an_applier_refusal_is_a_recoverable_error(
    offline_settings: Settings, tmp_path: Path
) -> None:
    kb = research_kb()
    events = await run(MSFT_QUESTION, kb, offline_settings, tmp_path, applier=Refusing())
    errors = [e.event for e in events if isinstance(e.event, RunError)]
    assert [(e.code, e.recoverable) for e in errors] == [("validation_failed", True)]
    assert "jmap-0" in errors[0].message
    assert events[-1].event.type == "run.done"
    assert not is_judged(kb.load_spec(RUN_ID))


def test_later_research_leaves_the_judge_slots_alone() -> None:
    spec = make_spec()
    edge = next(e for e in spec.edges if e.edge_id == "nvda>meta:customer")
    base = next(s for s in spec.slots if s.slot_id == "edge:nvda>meta:customer:exists")
    judge_owned = [
        base.model_copy(
            update={
                "slot_id": f"edge:nvda>meta:customer:{name}",
                "kind": kind,
                "status": SlotStatus.FILLED,
                "n_eff": 1.0,
                "age_days": None,
                "owner": JUDGE,
            }
        )
        for name, kind in (("reach", SlotKind.EDGE_REACH), ("sign", SlotKind.EDGE_SIGN))
    ]
    kind_only = judge_owned[0].model_copy(
        update={
            "slot_id": "edge:nvda>meta:customer:gain",
            "kind": SlotKind.EDGE_GAIN,
            "owner": None,
        }
    )
    judge_owned.append(kind_only)
    moved = edge.model_copy(update={"exposure_n_eff": 9.0, "p_exists": 0.5})
    assert refresh_edge_slots(judge_owned, [moved], spec.shock.as_of) == judge_owned
    assert refresh_edge_slots([base], [moved], spec.shock.as_of) != [base]


def add_round_two_evidence(context: RunContext) -> None:
    spec = context.working_spec()
    hub = spec.shock.target_id
    edge_slots = [
        s
        for s in spec.slots
        if s.slot_id.startswith(f"edge:{hub}>") and s.slot_id.endswith(":exposure")
    ]
    spare = sorted({x for s in edge_slots for x in s.evidence_ids})
    target = next(s for s in edge_slots if set(spare) - set(s.evidence_ids))
    extra = sorted(set(spare) - set(target.evidence_ids))[0]
    grown = target.model_copy(update={"evidence_ids": [*target.evidence_ids, extra]})
    commit_spec(
        context,
        spec.model_copy(update={"slots": [grown if s is target else s for s in spec.slots]}),
    )


async def test_an_identical_fork_reuses_the_parent_judgement_after_round_two_adds_evidence(
    offline_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rounds: list[int] = []

    async def round_with_evidence(context: RunContext, round_no: int, steps: RoundSteps) -> bool:
        rounds.append(round_no)
        if round_no == 2:
            add_round_two_evidence(context)
            return True
        return await research_round(context, round_no, steps)

    monkeypatch.setattr(orchestrator, "research_round", round_with_evidence)
    monkeypatch.setattr(orchestrator, "gap_slot", lambda slot: True)
    kb = research_kb()
    parent = judged(await run(MSFT_QUESTION, kb, offline_settings, tmp_path))
    assert rounds == [1, 2]
    latest = kb.load_spec(RUN_ID)
    unjudged = next(
        kb.load_spec(RUN_ID, v)
        for v in range(latest.spec_version, -1, -1)
        if not is_judged(kb.load_spec(RUN_ID, v))
    )
    stored = kb.judgement_set_for_spec(latest.input_hash)
    assert stored is not None
    fresh = hypothetical_input(unjudged, kb, unjudged.shock.as_of)
    assert pack_hash(fresh.pack) != stored.pack_hash

    async def no_calls(*args: object, **kwargs: object) -> JudgeOutcome:
        raise AssertionError("the fork paid for a fresh judgement")

    monkeypatch.setattr(judging, "judge", no_calls)
    events = await run(MSFT_QUESTION, kb, offline_settings, tmp_path, FORK_ID, {})
    shown = judged(events)
    assert {JudgementFlag.CACHED, JudgementFlag.FROM_PARENT_RUN} <= set(shown.flags)
    assert shown.judgement_set_key == parent.judgement_set_key
    assert shown.links == parent.links
    assert judge_slots(kb.load_spec(FORK_ID)) == judge_slots(latest)
    status = [e.event for e in events if isinstance(e.event, AgentStatus)]
    assert [(s.agent_id, s.cost_usd) for s in status] == [(JUDGE, 0.0)]


async def test_a_judgement_for_a_spec_already_judged_is_shown_but_not_applied(
    offline_settings: Settings, tmp_path: Path
) -> None:
    kb = InMemoryKB()
    spec = make_spec()
    applier = FakeApplier()
    judged_spec = applier.apply_judgements(spec, fake_judgement_set(spec))
    context = RunContext(
        request=RunRequest(run_id=RUN_ID, question=NVDA_QUESTION),
        settings=offline_settings,
        kb=kb,
        engine=create_engine(),
        viewer=make_viewer(),
        filings=FakeFilingSource(tmp_path),
        clock=FakeClock(),
        log=EventLog(RUN_ID, FakeClock()),
        mode=ResearchMode.OFFLINE,
        backend=None,
        budget=RunBudget(1.0),
        spec=judged_spec,
        judging=JudgeServices(applier, kb),
    )
    shown = fake_judgement_set(spec)
    pending = judging.PendingJudgement(fake_pack(spec), ready=JudgeOutcome(shown))
    await judging.join_judge(context, pending)
    context.log.close()
    events = [e.event async for e in context.log.drain()]
    added = [e for e in events if isinstance(e, JudgementAdded)]
    assert [e.flags for e in added] == [[*shown.flags, JudgementFlag.NOT_APPLIED]]
    assert len(applier.applied) == 1
    assert context.working_spec() is judged_spec
    assert kb.judgement_set_for_spec(judged_spec.input_hash) == shown
