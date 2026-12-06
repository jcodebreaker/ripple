from pathlib import Path

import pytest

import ripple_research.run.judging as judging
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import JudgementFlag, SlotKind, SlotStatus
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
    JudgementAdded,
    RunError,
    RunEvent,
    RunRequest,
    SimSnapshot,
)
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.judge.runner import JudgeOutcome
from ripple_research.run.judging import is_judged
from ripple_research.slots.edges import refresh_edge_slots
from ripple_testing import FakeFilingSource, InMemoryKB, make_spec
from ripple_testing.judging import FakeApplier
from ripple_testing.research import (
    FIXTURES,
    MSFT_QUESTION,
    NVDA_QUESTION,
    FakeClock,
    research_kb,
)

RUN_ID = "run_00000000000a"


async def run(
    question: str,
    kb: InMemoryKB,
    applier: FakeApplier,
    settings: Settings,
    tmp_path: Path,
    run_id: str = RUN_ID,
    overrides: dict[str, str] | None = None,
) -> list[RunEvent]:
    orchestrator = create_orchestrator(
        kb,
        create_engine(),
        SnapshotViewer(),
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


def link_flags(event: JudgementAdded) -> dict[str, set[JudgementFlag]]:
    return {link.judgement.edge_id: set(link.flags) for link in event.links if link.flags}


@pytest.mark.parametrize(
    ("question", "flags", "sector_moves"),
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
async def test_offline_runs_judge_the_links_before_the_final_simulation(
    question: str,
    flags: dict[str, set[JudgementFlag]],
    sector_moves: bool,
    offline_settings: Settings,
    tmp_path: Path,
) -> None:
    kb, applier = research_kb(), FakeApplier()
    events = await run(question, kb, applier, offline_settings, tmp_path)
    event = judged(events)
    assert link_flags(event) == flags
    assert event.flags == []
    assert event.sector is not None
    assert (event.sector.effect.mean != 1.0) is sector_moves
    position = next(i for i, e in enumerate(events) if isinstance(e.event, JudgementAdded))
    snapshots = [i for i, e in enumerate(events) if isinstance(e.event, SimSnapshot)]
    assert snapshots[0] < position < snapshots[-1]
    assert len(applier.applied) == 1
    final = kb.load_spec(RUN_ID)
    assert final.pipeline_version == JUDGED_PIPELINE_VERSION
    assert kb.ledger_entries(1)[0].model_ids["link_judge"] == "claude-opus-5-5"
    stored = kb.judgement_set_for_spec(final.input_hash)
    assert stored is not None
    assert stored.key == event.judgement_set_key


async def test_the_same_question_on_the_same_day_reuses_the_judgement(
    offline_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb = research_kb()
    first = await run(MSFT_QUESTION, kb, FakeApplier(), offline_settings, tmp_path)

    async def no_calls(*args: object, **kwargs: object) -> JudgeOutcome:
        raise AssertionError("the judge was called again")

    monkeypatch.setattr(judging, "judge", no_calls)
    second = await run(
        MSFT_QUESTION, kb, FakeApplier(), offline_settings, tmp_path, "run_00000000000b"
    )
    cached = judged(second)
    assert JudgementFlag.CACHED in cached.flags
    assert cached.judgement_set_key == judged(first).judgement_set_key
    assert cached.links == judged(first).links
    hashes = {kb.load_spec(r).input_hash for r in (RUN_ID, "run_00000000000b")}
    assert len(hashes) == 1


async def test_a_cap_below_the_reserve_skips_the_judge_and_says_so(
    offline_settings: Settings, tmp_path: Path
) -> None:
    settings = offline_settings.model_copy(update={"cost_cap_usd": 1.0})
    applier = FakeApplier()
    events = await run(NVDA_QUESTION, research_kb(), applier, settings, tmp_path)
    errors = [e.event for e in events if isinstance(e.event, RunError)]
    assert [(e.code, e.recoverable) for e in errors] == [("judge_budget", True)]
    event = judged(events)
    assert event.flags == [JudgementFlag.JUDGE_BUDGET]
    assert all(link.flags == [JudgementFlag.JUDGE_BUDGET] for link in event.links)
    assert applier.applied == []


@pytest.mark.parametrize(
    ("overrides", "reused"), [({"magnitude": "0.30"}, False), ({}, True)], ids=["new", "same"]
)
async def test_a_fork_judges_its_own_unjudged_spec_once(
    offline_settings: Settings, tmp_path: Path, overrides: dict[str, str], reused: bool
) -> None:
    kb, applier = research_kb(), FakeApplier()
    parent = judged(await run(MSFT_QUESTION, kb, applier, offline_settings, tmp_path))
    fork_id = "run_00000000000b"
    events = await run(MSFT_QUESTION, kb, applier, offline_settings, tmp_path, fork_id, overrides)
    shown = judged(events)
    assert (JudgementFlag.FROM_PARENT_RUN in shown.flags) is reused
    assert (JudgementFlag.CACHED in shown.flags) is reused
    assert (shown.judgement_set_key == parent.judgement_set_key) is reused
    assert len(applier.applied) == 2
    assert not any(is_judged(spec) for spec, _ in applier.applied)
    assert kb.load_spec(fork_id).pipeline_version == JUDGED_PIPELINE_VERSION


def test_later_research_leaves_the_judge_slots_alone() -> None:
    spec = make_spec()
    edge = next(e for e in spec.edges if e.edge_id == "nvda>meta:customer")
    base = next(s for s in spec.slots if s.slot_id == "edge:nvda>meta:customer:exists")
    judge_slots = [
        base.model_copy(
            update={
                "slot_id": f"edge:nvda>meta:customer:{name}",
                "kind": kind,
                "status": SlotStatus.FILLED,
                "n_eff": 1.0,
                "age_days": None,
                "owner": "link_judge",
            }
        )
        for name, kind in (("reach", SlotKind.EDGE_REACH), ("sign", SlotKind.EDGE_SIGN))
    ]
    moved = edge.model_copy(update={"exposure_n_eff": 9.0, "p_exists": 0.5})
    assert refresh_edge_slots(judge_slots, [moved], spec.shock.as_of) == judge_slots
    assert refresh_edge_slots([base], [moved], spec.shock.as_of) != [base]
