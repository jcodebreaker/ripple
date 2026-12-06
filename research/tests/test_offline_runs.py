import json
from collections import Counter
from pathlib import Path

import pytest

from ripple_contracts.enums import EdgeChange, Stage
from ripple_contracts.models import (
    EdgeUpdated,
    EvidenceAdded,
    RunDone,
    RunEvent,
    SimSnapshot,
)
from ripple_contracts.settings import Settings
from ripple_research.backends.fixtures import load_manifest
from ripple_research.text.grammar import NOT_TEMPLATE
from ripple_testing.research import (
    FIXTURES,
    MSFT_QUESTION,
    NVDA_QUESTION,
    RecordingViewer,
    research_kb,
    run_with,
)

NVDA_NOT_NAMED = "Nvidia is not named in the quote's sentence or paragraph"
MSFT_NOT_NAMED = "Microsoft is not named in the quote's sentence or paragraph"


def types(events: list[RunEvent]) -> list[str]:
    return [e.event.type for e in events]


def snapshot_stages(events: list[RunEvent]) -> list[Stage]:
    return [e.event.snapshot.stage for e in events if isinstance(e.event, SimSnapshot)]


@pytest.mark.parametrize(
    ("question", "rejected", "unfilled"),
    [
        (
            NVDA_QUESTION,
            {
                ("edge:nvda>tsmc:supplier:exposure", NVDA_NOT_NAMED),
                ("edge:nvda>smci:customer:exposure", NVDA_NOT_NAMED),
            },
            {"edge:nvda>tsmc:supplier:exposure", "edge:nvda>smci:customer:exposure"},
        ),
        (
            MSFT_QUESTION,
            {
                ("edge:msft>anet:supplier:exposure", MSFT_NOT_NAMED),
                ("edge:msft>nvda:supplier:exposure", MSFT_NOT_NAMED),
                ("edge:msft>anet:supplier:exposure", NOT_TEMPLATE),
            },
            {
                "edge:msft>nvda:supplier:exposure",
                "edge:msft>anet:supplier:exposure",
                "shock:priced_in",
            },
        ),
    ],
)
async def test_offline_run(
    tmp_path: Path,
    offline_settings: Settings,
    question: str,
    rejected: set[tuple[str, str]],
    unfilled: set[str],
) -> None:
    kb, viewer = research_kb(), RecordingViewer()
    before = next(
        e for e in kb.edges_between(["nvda", "meta"]) if e.edge_id.startswith("nvda>meta")
    )
    events = await run_with(kb, viewer, offline_settings, tmp_path, question, "run_000000000001")
    kinds = types(events)
    assert kinds[:4] == ["run.started", "shock.parsed", "sim.snapshot", "slot.status"]
    assert kinds[-3:] == ["sim.snapshot", "sim.diff", "run.done"]
    assert snapshot_stages(events) == [Stage.V0, Stage.V1, Stage.FINAL]
    v1 = next(i for i, e in enumerate(events) if snapshot_stages([e]) == [Stage.V1])
    assert kinds[v1 + 1] == "sim.diff"
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    for event in events:
        assert RunEvent.model_validate(json.loads(event.model_dump_json())) == event
    assert "run.error" not in kinds

    evidence = [e.event for e in events if isinstance(e.event, EvidenceAdded)]
    assert {(e.slot_id, e.reason) for e in evidence if not e.accepted} == rejected
    assert sum(not e.accepted for e in evidence) == len(rejected)
    assert sum(e.accepted for e in evidence) >= 5
    assert all(e.evidence.claim.extractor_model == "hand-authored" for e in evidence)

    updates = [e.event for e in events if isinstance(e.event, EdgeUpdated)]
    confirmed = [u for u in updates if u.edge.edge_id == before.edge_id]
    assert len(confirmed) == 1
    assert confirmed[0].change == EdgeChange.CONFIRMED
    edge = confirmed[0].edge
    assert edge.inferred == before.inferred
    assert edge.exposure_basis == before.exposure_basis
    assert edge.exposure_mean == before.exposure_mean
    assert set(before.evidence_ids) < set(edge.evidence_ids)

    done = events[-1].event
    assert isinstance(done, RunDone)
    assert set(done.unfilled_slot_ids) == unfilled
    assert done.ledger_id is not None
    assert kb.ledger_entries(1)[0].ledger_id == done.ledger_id
    assert kb.ledger_verify()

    latest = kb.load_spec("run_000000000001").spec_version
    saved = {kb.load_spec("run_000000000001", v).input_hash for v in range(1, latest + 1)}
    hashes = [e.event.snapshot.spec_hash for e in events if isinstance(e.event, SimSnapshot)]
    assert len(hashes) == 3
    assert set(hashes) <= saved
    assert viewer.diffs == [(hashes[0], hashes[1]), (hashes[1], hashes[2])]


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
