import json
from collections import Counter

import pytest

from ripple_contracts.enums import EdgeChange, Stage
from ripple_contracts.models import (
    EdgeUpdated,
    EvidenceAdded,
    RunDone,
    RunEvent,
    SimSnapshot,
)
from ripple_research.backends.fixtures import load_manifest
from ripple_research.text.grammar import NOT_TEMPLATE
from ripple_testing.research import FIXTURES, MSFT_QUESTION, NVDA_QUESTION, Runner, research_kb


def types(events: list[RunEvent]) -> list[str]:
    return [e.event.type for e in events]


def snapshot_stages(events: list[RunEvent]) -> list[Stage]:
    return [e.event.snapshot.stage for e in events if isinstance(e.event, SimSnapshot)]


@pytest.mark.parametrize(("question", "refused"), [(NVDA_QUESTION, 2), (MSFT_QUESTION, 3)])
async def test_offline_run_follows_the_pipeline(
    run_question: Runner, question: str, refused: int
) -> None:
    kb = research_kb()
    events = await run_question(question, kb=kb)
    kinds = types(events)
    assert kinds[:4] == ["run.started", "shock.parsed", "sim.snapshot", "slot.status"]
    assert kinds[-3:] == ["sim.snapshot", "sim.diff", "run.done"]
    assert snapshot_stages(events) == [Stage.V0, Stage.V1, Stage.FINAL]
    v1 = next(i for i, e in enumerate(events) if snapshot_stages([e]) == [Stage.V1])
    assert kinds[v1 + 1] == "sim.diff"
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    for event in events:
        assert RunEvent.model_validate(json.loads(event.model_dump_json())) == event
    evidence = [e.event for e in events if isinstance(e.event, EvidenceAdded)]
    assert sum(not e.accepted for e in evidence) == refused
    assert sum(e.accepted for e in evidence) >= 5
    assert all(e.evidence.claim.extractor_model == "hand-authored" for e in evidence)
    assert "run.error" not in kinds
    done = events[-1].event
    assert isinstance(done, RunDone)
    assert done.ledger_id is not None
    assert kb.ledger_entries(1)[0].ledger_id == done.ledger_id
    assert kb.ledger_verify()


@pytest.mark.parametrize("question", [NVDA_QUESTION, MSFT_QUESTION])
async def test_existence_evidence_confirms_an_inferred_edge_without_a_basis_change(
    run_question: Runner, question: str
) -> None:
    kb = research_kb()
    before = next(
        e for e in kb.edges_between(["nvda", "meta"]) if e.edge_id.startswith("nvda>meta")
    )
    events = await run_question(question, kb=kb)
    updates = [e.event for e in events if isinstance(e.event, EdgeUpdated)]
    confirmed = [u for u in updates if u.edge.edge_id == before.edge_id]
    assert len(confirmed) == 1
    assert confirmed[0].change == EdgeChange.CONFIRMED
    edge = confirmed[0].edge
    assert edge.inferred == before.inferred
    assert edge.exposure_basis == before.exposure_basis
    assert edge.exposure_mean == before.exposure_mean
    assert set(before.evidence_ids) < set(edge.evidence_ids)


@pytest.mark.parametrize(
    ("question", "rejected"),
    [
        (
            NVDA_QUESTION,
            {
                (
                    "edge:nvda>tsmc:supplier:exposure",
                    "Nvidia is not named in the quote's sentence or paragraph",
                ),
                (
                    "edge:nvda>smci:customer:exposure",
                    "Nvidia is not named in the quote's sentence or paragraph",
                ),
            },
        ),
        (
            MSFT_QUESTION,
            {
                (
                    "edge:msft>anet:supplier:exposure",
                    "Microsoft is not named in the quote's sentence or paragraph",
                ),
                (
                    "edge:msft>nvda:supplier:exposure",
                    "Microsoft is not named in the quote's sentence or paragraph",
                ),
                ("edge:msft>anet:supplier:exposure", NOT_TEMPLATE),
            },
        ),
    ],
)
async def test_rejections_carry_their_reasons(
    run_question: Runner, question: str, rejected: set[tuple[str, str]]
) -> None:
    events = await run_question(question)
    found = {
        (e.event.slot_id, e.event.reason)
        for e in events
        if isinstance(e.event, EvidenceAdded) and not e.event.accepted
    }
    assert found == rejected


@pytest.mark.parametrize("scenario", ["nvda_ceo_departure", "msft_capex_cut"])
def test_fixture_manifest_shape(scenario: str) -> None:
    manifest = load_manifest(FIXTURES / scenario)
    roles = Counter(
        c.key.rsplit(":", 2)[0] if c.role == "extractor" else c.key for c in manifest.calls
    )
    assert "planner:1:0" in roles
    assert "planner:2:0" in roles
    assert {"link_researcher:1:0", "link_researcher:1:1", "link_researcher:2:0"} <= set(roles)
    assert {"analogue_researcher:1:0", "player_profiler:1:0"} <= set(roles)
    extracted = {c.key.split(":")[2] for c in manifest.calls if c.role == "extractor"}
    assert len(extracted) >= 6
    assert manifest.recorded_with.startswith("hand-authored")
    assert all(d.url.startswith("https://www.sec.gov/Archives/") for d in manifest.documents)


async def test_replay_is_repeatable(run_question: Runner) -> None:
    first = await run_question(NVDA_QUESTION, run_id="run_000000000001")
    second = await run_question(NVDA_QUESTION, run_id="run_000000000001")
    assert types(first) == types(second)


@pytest.mark.parametrize(
    ("question", "unfilled"),
    [
        (NVDA_QUESTION, {"edge:nvda>tsmc:supplier:exposure", "edge:nvda>smci:customer:exposure"}),
        (
            MSFT_QUESTION,
            {
                "edge:msft>nvda:supplier:exposure",
                "edge:msft>anet:supplier:exposure",
                "shock:priced_in",
            },
        ),
    ],
)
async def test_slots_without_verified_evidence_end_unfilled(
    run_question: Runner, question: str, unfilled: set[str]
) -> None:
    events = await run_question(question)
    done = events[-1].event
    assert isinstance(done, RunDone)
    assert set(done.unfilled_slot_ids) == unfilled
