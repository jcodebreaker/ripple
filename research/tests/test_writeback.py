from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from ripple_contracts.dists import Bernoulli, BernoulliParams, Beta, BetaParams
from ripple_contracts.enums import (
    ClaimUnit,
    DistKind,
    ExposureBasis,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import (
    Claim,
    Document,
    Edge,
    EdgeUpdated,
    Evidence,
    RunEvent,
    SimSnapshot,
    Slot,
)
from ripple_contracts.settings import Settings
from ripple_research.errors import InvalidSlotError
from ripple_research.slotref import edge_ref
from ripple_research.slots.merge import best_exposure, evidence_pool, merge_exposure
from ripple_research.slots.writeback import EdgeFill, same_version, updated_edge
from ripple_testing import InMemoryKB
from ripple_testing.research import (
    MSFT_QUESTION,
    NVDA_QUESTION,
    RecordingViewer,
    research_kb,
    research_kb_data,
    run_with,
)

NOW = datetime(2026, 12, 4, tzinfo=UTC)
EXPOSURE = "edge:msft>anet:supplier:exposure"
EXISTS = "edge:msft>anet:supplier:exists"


def evidence(sha: str, value: float | None, published: date, period: str | None = None) -> Evidence:
    document = Document(
        doc_id="doc_" + sha[:16],
        url="https://www.sec.gov/Archives/" + sha[:8],
        title="t",
        publisher="SEC",
        tier=SourceTier.FILING,
        published_at=published,
        fetched_at=NOW,
        sha256=sha,
        storage_path="x",
    )
    claim = Claim(
        claim_id="clm_" + sha[:16],
        doc_id=document.doc_id,
        span_start=0,
        span_end=30,
        quote="q" * 30,
        slot_kind=SlotKind.EDGE_EXPOSURE if value is not None else SlotKind.EDGE_EXISTS,
        subject_id="msft",
        object_id="anet",
        value=value,
        unit=ClaimUnit.FRACTION if value is not None else ClaimUnit.TEXT,
        period=period,
        extractor_model="m",
        verifier_result=VerifierResult.EXACT if value is not None else VerifierResult.PARTIAL,
        created_at=NOW,
    )
    return scored_evidence(claim, document)


def exposure_slot() -> Slot:
    return Slot(
        slot_id=EXPOSURE,
        kind=SlotKind.EDGE_EXPOSURE,
        subject_id="anet",
        label="l",
        dist=Beta(kind=DistKind.BETA, params=BetaParams(mean=0.2, n_eff=40)),
        confidence=0.6,
        n_eff=40,
        status=SlotStatus.OPEN,
    )


def prior_edge() -> Edge:
    edge = next(
        e for e in InMemoryKB().edges_between(["msft", "anet"]) if e.edge_id == "msft>anet:supplier"
    )
    update = {"exposure_basis": ExposureBasis.CLASS_PRIOR, "inferred": True}
    return edge.model_copy(update={**update, "tier": SourceTier.INFERENCE})


def test_exposure_uses_the_latest_period_only() -> None:
    old = evidence("a" * 64, 0.20, date(2025, 2, 19), "FY2024")
    new = evidence("b" * 64, 0.26, date(2026, 2, 17), "FY2025")
    merged = merge_exposure(exposure_slot(), evidence_pool([old], [new]), [new])
    assert merged is not None
    assert isinstance(merged.dist, Beta)
    assert merged.dist.params.mean == pytest.approx(0.26)
    assert merged.evidence_ids == sorted([old.evidence_id, new.evidence_id])
    assert best_exposure([old, new]) == new


def test_write_back_discloses_the_best_latest_value() -> None:
    new = evidence("b" * 64, 0.26, date(2026, 2, 17), "FY2025")
    merged = merge_exposure(exposure_slot(), [new], [new])
    ref = edge_ref(EXPOSURE)
    assert ref is not None
    written = updated_edge(prior_edge(), EdgeFill(ref.edge, merged, None, [new]), NOW)
    assert written.exposure_mean == pytest.approx(0.26)
    assert written.exposure_basis == ExposureBasis.DISCLOSED
    assert not written.inferred
    assert written.period == "FY2025"
    assert written.tier == SourceTier.FILING
    assert written.valid_from == date(2026, 2, 17)


def test_a_new_latest_period_takes_its_own_confidence() -> None:
    new = evidence("b" * 64, 0.26, date(2026, 2, 17), "FY2025")
    merged = merge_exposure(exposure_slot(), [new], [new])
    ref = edge_ref(EXPOSURE)
    assert merged is not None
    assert ref is not None
    confident = prior_edge().model_copy(update={"confidence": 0.99, "period": "FY2024"})
    written = updated_edge(confident, EdgeFill(ref.edge, merged, None, [new]), NOW)
    assert written.confidence == pytest.approx(merged.confidence)
    assert written.confidence < 0.99
    again = updated_edge(written, EdgeFill(ref.edge, merged, None, [new]), NOW)
    assert again.confidence == written.confidence
    same = confident.model_copy(update={"period": "FY2025"})
    kept = updated_edge(same, EdgeFill(ref.edge, merged, None, [new]), NOW)
    assert kept.confidence == 0.99


def test_write_back_rejects_a_slot_with_the_wrong_distribution() -> None:
    new = evidence("b" * 64, 0.26, date(2026, 2, 17), "FY2025")
    wrong = exposure_slot().model_copy(
        update={"dist": Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.5))}
    )
    ref = edge_ref(EXPOSURE)
    assert ref is not None
    with pytest.raises(InvalidSlotError, match="bernoulli"):
        updated_edge(prior_edge(), EdgeFill(ref.edge, wrong, None, [new]), NOW)
    with pytest.raises(InvalidSlotError, match="beta"):
        updated_edge(prior_edge(), EdgeFill(ref.edge, None, exposure_slot(), [new]), NOW)


def test_edge_ref_rejects_an_unreadable_slot_id() -> None:
    assert edge_ref("shock:priced_in") is None
    with pytest.raises(InvalidSlotError):
        edge_ref("edge:msft>anet")


def test_existence_only_evidence_keeps_the_basis() -> None:
    seen = evidence("c" * 64, None, date(2026, 2, 17))
    exists = Slot(
        slot_id=EXISTS,
        kind=SlotKind.EDGE_EXISTS,
        subject_id="anet",
        label="l",
        dist=Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.95)),
        confidence=0.7,
        n_eff=2,
        status=SlotStatus.FILLED,
    )
    ref = edge_ref(EXISTS)
    assert ref is not None
    edge = prior_edge()
    written = updated_edge(edge, EdgeFill(ref.edge, None, exists, [seen]), NOW)
    assert written.exposure_basis == ExposureBasis.CLASS_PRIOR
    assert written.inferred
    assert written.tier == SourceTier.INFERENCE
    assert written.p_exists == pytest.approx(0.95)
    assert written.confidence == pytest.approx(max(edge.confidence, 0.7))
    again = updated_edge(written, EdgeFill(ref.edge, None, exists, [seen]), NOW.replace(day=5))
    assert same_version(written, again)


class CountingKB(InMemoryKB):
    def __init__(self) -> None:
        super().__init__(research_kb_data())
        self.upserts = 0

    def upsert_edge(self, edge: Edge) -> Edge:
        self.upserts += 1
        return super().upsert_edge(edge)


def snapshots(events: list[RunEvent]) -> list[SimSnapshot]:
    return [e.event for e in events if isinstance(e.event, SimSnapshot)]


@pytest.mark.xfail(
    strict=True,
    reason="real engine: value of information drifts on rerun, docs/DECISIONS.md P48 (b)",
)
@pytest.mark.parametrize("question", [NVDA_QUESTION, MSFT_QUESTION])
async def test_reruns_reach_a_fixed_point(
    tmp_path: Path, offline_settings: Settings, question: str
) -> None:
    kb = CountingKB()
    finals: list[tuple[str, int]] = []
    upserts: list[int] = []
    for run_id in ("run_000000000001", "run_000000000002", "run_000000000003"):
        before = kb.upserts
        events = await run_with(kb, RecordingViewer(), offline_settings, tmp_path, question, run_id)
        upserts.append(kb.upserts - before)
        assert sum(isinstance(e.event, EdgeUpdated) for e in events) == upserts[-1]
        final = snapshots(events)[-1].snapshot
        finals.append((final.spec_hash, final.seed))
    assert upserts[0] > 0
    assert upserts[1:] == [0, 0]
    assert finals[0] == finals[1] == finals[2]
    first, third = kb.load_spec("run_000000000001"), kb.load_spec("run_000000000003")
    assert first.slots == third.slots
    assert first.edges == third.edges


async def test_same_question_on_fresh_kbs_gives_the_same_hash_and_seed(
    tmp_path: Path, offline_settings: Settings
) -> None:
    found = []
    for run_id in ("run_000000000001", "run_000000000002"):
        events = await run_with(
            research_kb(), RecordingViewer(), offline_settings, tmp_path, NVDA_QUESTION, run_id
        )
        found.append([(s.snapshot.spec_hash, s.snapshot.seed) for s in snapshots(events)])
    assert found[0] == found[1]


@pytest.mark.parametrize("question", [NVDA_QUESTION, MSFT_QUESTION])
async def test_every_snapshot_has_its_spec_saved_and_diffs_use_it(
    tmp_path: Path, offline_settings: Settings, question: str
) -> None:
    kb, viewer = research_kb(), RecordingViewer()
    events = await run_with(kb, viewer, offline_settings, tmp_path, question, "run_000000000001")
    latest = kb.load_spec("run_000000000001").spec_version
    saved = {kb.load_spec("run_000000000001", v).input_hash for v in range(1, latest + 1)}
    hashes = [s.snapshot.spec_hash for s in snapshots(events)]
    assert len(hashes) == 3
    assert set(hashes) <= saved
    assert viewer.diffs == [(hashes[0], hashes[1]), (hashes[1], hashes[2])]
