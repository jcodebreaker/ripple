import hashlib
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import (
    ClaimUnit,
    ResearchMode,
    ShockClass,
    SlotKind,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.models import Claim, Document, LedgerEntry, LedgerNode
from ripple_contracts.testing import InMemoryKB, make_snapshot, make_spec
from ripple_contracts.testing.mini_kb import load_mini_kb

NOW = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture
def kb() -> InMemoryKB:
    return InMemoryKB()


def _document(text: str) -> Document:
    digest = hashlib.sha256(text.encode()).hexdigest()
    return Document(
        doc_id="doc_" + digest[:16],
        url="https://example.com/new.txt",
        title="New",
        publisher="Synthetic",
        tier=SourceTier.NEWS,
        published_at=None,
        fetched_at=NOW,
        sha256=digest,
        storage_path=f"synthetic/{digest}.txt",
    )


def _entry(run_id: str) -> LedgerEntry:
    node = LedgerNode(
        entity_id="nvda",
        us_sessions=1,
        total_p05=-9.0,
        total_p10=-7.0,
        total_p50=-3.0,
        total_p90=1.0,
        total_p95=2.0,
        effect_p50=-3.0,
    )
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=NOW,
        run_id=run_id,
        snapshot_id=f"{run_id}:v3",
        question="q",
        pipeline_version="p1.0.0",
        engine_version="0.0.0-fake",
        model_ids={},
        model_cutoffs={},
        research_mode=ResearchMode.OFFLINE,
        spec_hash="h",
        seed=1,
        nodes=[node],
        branch_probs={"hold": 1.0},
        resolution_rule="hub_move_day:nvda:3sigma",
        prev_hash="",
        entry_hash="",
    )


def test_mini_kb_is_marked_synthetic_and_sized() -> None:
    data = load_mini_kb()
    assert data.synthetic is True
    assert len(data.entities) == 13
    assert len(data.edges) == 16
    for shock_class in ShockClass:
        assert len([e for e in data.events if e.shock_class == shock_class]) == 6


def test_entities(kb: InMemoryKB) -> None:
    ids = [e.entity_id for e in kb.list_entities()]
    assert ids == sorted(ids)
    assert "nvda" in ids
    assert kb.get_entity("tsmc").short_name == "TSMC"
    with pytest.raises(NotFoundError):
        kb.get_entity("nope")


def test_resolve_entity_matches_whole_names(kb: InMemoryKB) -> None:
    assert [e.entity_id for e in kb.resolve_entity("What if NVIDIA's CEO left?")] == ["nvda"]
    found = kb.resolve_entity("Taiwan Semiconductor and SK hynix Inc.")
    assert [e.entity_id for e in found] == ["skhynix", "tsmc"]
    assert kb.resolve_entity("much ado about nothing") == []


def test_neighbourhood_walks_shock_direction(kb: InMemoryKB) -> None:
    sub = kb.neighbourhood("nvda", hops=2)
    assert sub.hops["nvda"] == 0
    assert sub.hops["tsmc"] == 1
    assert sub.hops["asml"] == 2
    assert len(sub.entities) == 13
    assert all(e.src_id in sub.hops and e.dst_id in sub.hops for e in sub.edges)
    one = kb.neighbourhood("nvda", hops=1)
    assert "asml" not in one.hops
    with pytest.raises(NotFoundError):
        kb.neighbourhood("nope", hops=1)


def test_edges_between_and_market_state(kb: InMemoryKB) -> None:
    edges = kb.edges_between(["nvda", "tsmc", "asml"])
    assert [e.edge_id for e in edges] == ["nvda>tsmc:supplier", "tsmc>asml:supplier"]
    states = kb.market_state(["tsmc", "nvda"])
    assert [s.entity_id for s in states] == ["tsmc", "nvda"]
    with pytest.raises(NotFoundError):
        kb.market_state(["nvda", "nope"])
    assert kb.theme_vol_daily() > 0


def test_upsert_supersedes_current_version_and_keeps_history(kb: InMemoryKB) -> None:
    old = kb.edges_between(["nvda", "tsmc"])[0]
    later = datetime(2027, 3, 1, tzinfo=UTC)
    new = old.model_copy(update={"exposure_mean": 0.2, "recorded_at": later})
    assert kb.upsert_edge(new) == new
    assert kb.edges_between(["nvda", "tsmc"]) == [new]
    assert kb.edges_between(["nvda", "tsmc"], as_of=date(2027, 1, 1))[0].exposure_mean == 0.12
    assert kb.edges_between(["nvda", "tsmc"], as_of=date(2027, 6, 1)) == [new]
    assert kb.edges_between(["nvda", "tsmc"], as_of=date(2024, 6, 1)) == []


def test_upsert_of_a_closed_period_keeps_the_open_version(kb: InMemoryKB) -> None:
    current = kb.edges_between(["nvda", "tsmc"])[0]
    closed = current.model_copy(
        update={
            "exposure_mean": 0.1,
            "period": "FY2024",
            "valid_from": date(2024, 1, 1),
            "valid_to": date(2025, 1, 1),
            "recorded_at": datetime(2024, 1, 1, tzinfo=UTC),
        }
    )
    kb.upsert_edge(closed)
    kb.upsert_edge(closed.model_copy(update={"exposure_mean": 0.11}))
    assert kb.edges_between(["nvda", "tsmc"]) == [current]
    history = kb.edges_between(["nvda", "tsmc"], as_of=date(2024, 6, 1))
    assert [e.exposure_mean for e in history] == [0.11]


def test_upsert_rejects_unknown_entities(kb: InMemoryKB) -> None:
    edge = kb.edges_between(["nvda", "tsmc"])[0]
    with pytest.raises(NotFoundError):
        kb.upsert_edge(edge.model_copy(update={"dst_id": "nope"}))


def test_events_and_params(kb: InMemoryKB) -> None:
    events = kb.events(ShockClass.KEY_PERSON_DEPARTURE)
    assert len(events) == 6
    assert [e.event_date for e in events] == sorted(e.event_date for e in events)
    added = events[0].model_copy(update={"event_id": "evt_new"})
    assert kb.add_event(added) == added
    assert len(kb.events(ShockClass.KEY_PERSON_DEPARTURE)) == 7
    names = [p.name for p in kb.model_params()]
    assert names == sorted(names)
    assert "kappa_supplier" in names


def test_seeded_evidence_points_at_stored_text(kb: InMemoryKB) -> None:
    edge = kb.edges_between(["nvda", "tsmc"])[0]
    [evidence] = kb.evidence(edge.evidence_ids)
    claim = evidence.claim
    text = kb.document_text(claim.doc_id)
    assert text[claim.span_start : claim.span_end] == claim.quote
    assert kb.document(claim.doc_id) == evidence.document
    with pytest.raises(NotFoundError):
        kb.evidence(["clm_missing"])
    with pytest.raises(NotFoundError):
        kb.document_text("doc_missing")


def test_added_documents_and_claims_become_evidence(kb: InMemoryKB) -> None:
    text = "A new synthetic note about Nvidia and TSMC."
    document = _document(text)
    assert kb.add_document(document, text) == document
    assert kb.add_document(document, text) == document
    claim = Claim(
        claim_id="clm_0000000000000001",
        doc_id=document.doc_id,
        span_start=0,
        span_end=len(text),
        quote=text,
        slot_kind=SlotKind.EDGE_EXISTS,
        subject_id="tsmc",
        object_id="nvda",
        unit=ClaimUnit.TEXT,
        extractor_model="synthetic",
        verifier_result=VerifierResult.PARTIAL,
        created_at=NOW,
    )
    assert kb.add_claim(claim) == claim
    [evidence] = kb.evidence([claim.claim_id])
    assert evidence.recency == pytest.approx(0.5)
    assert evidence.score == pytest.approx(0.6 * 0.6 * 0.5)
    assert evidence.origin_key == "example.com:undated"
    with pytest.raises(ValidationFailed):
        kb.add_document(document, text + " changed")
    with pytest.raises(NotFoundError):
        kb.add_claim(claim.model_copy(update={"doc_id": "doc_missing"}))


def test_specs_and_snapshots_round_trip(kb: InMemoryKB) -> None:
    spec = make_spec(kb=kb)
    kb.save_spec(spec)
    kb.save_spec(spec.model_copy(update={"spec_version": 2}))
    assert kb.load_spec(spec.run_id).spec_version == 2
    assert kb.load_spec(spec.run_id, 1) == spec
    first = make_snapshot(spec, version=1)
    kb.save_snapshot(first)
    kb.save_snapshot(first.model_copy(update={"version": 2}))
    assert kb.load_snapshot(spec.run_id).version == 2
    assert kb.load_snapshot(spec.run_id, 1) == first
    with pytest.raises(NotFoundError):
        kb.load_spec("run_missing")
    with pytest.raises(NotFoundError):
        kb.load_snapshot(spec.run_id, 9)


def test_ledger_chains_hashes(kb: InMemoryKB) -> None:
    assert kb.ledger_verify() is True
    first = kb.ledger_append(_entry("run_a"))
    second = kb.ledger_append(_entry("run_b"))
    assert first.seq == 1
    assert first.prev_hash == "0" * 64
    assert second.prev_hash == first.entry_hash
    assert second.ledger_id == "led_" + second.entry_hash[:12]
    assert kb.ledger_entries(1) == [second]
    assert kb.ledger_entries(10) == [second, first]
    assert kb.ledger_verify() is True
