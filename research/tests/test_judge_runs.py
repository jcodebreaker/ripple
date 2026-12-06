import re
from pathlib import Path

import pytest

import ripple_research.run.judging as judging
from ripple_contracts.enums import JudgementFlag, SlotKind, SlotStatus
from ripple_contracts.judgement import JudgementSet
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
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
from ripple_research import create_orchestrator
from ripple_research.judge.runner import JudgeOutcome
from ripple_research.run.judging import is_judged
from ripple_research.slots.edges import refresh_edge_slots
from ripple_testing import FakeFilingSource, InMemoryKB, make_spec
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
    moved = edge.model_copy(update={"exposure_n_eff": 9.0, "p_exists": 0.5})
    assert refresh_edge_slots(judge_owned, [moved], spec.shock.as_of) == judge_owned
    assert refresh_edge_slots([base], [moved], spec.shock.as_of) != [base]
