import hashlib
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import (
    ClaimUnit,
    ShockClass,
    SlotKind,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.evidence import origin_key
from ripple_contracts.models import Claim, Document
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.testing import InMemoryKB, make_snapshot, make_spec
from ripple_contracts.testing.mini_kb import load_mini_kb
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.testing import make_entry

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def make_document(text: str) -> Document:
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


def test_entities(any_kb: KnowledgeBase) -> None:
    ids = [e.entity_id for e in any_kb.list_entities()]
    assert ids == sorted(ids)
    assert any_kb.get_entity("tsmc").short_name == "TSMC"
    with pytest.raises(NotFoundError):
        any_kb.get_entity("nope")


def test_resolve_entity_matches_whole_names(any_kb: KnowledgeBase) -> None:
    assert [e.entity_id for e in any_kb.resolve_entity("What if NVIDIA's CEO left?")] == ["nvda"]
    found = any_kb.resolve_entity("Taiwan Semiconductor and SK hynix Inc.")
    assert [e.entity_id for e in found] == ["skhynix", "tsmc"]
    assert any_kb.resolve_entity("much ado about nothing") == []


def test_neighbourhood_walks_shock_direction(any_kb: KnowledgeBase) -> None:
    sub = any_kb.neighbourhood("nvda", hops=2)
    assert sub.hops["nvda"] == 0
    assert sub.hops["tsmc"] == 1
    assert sub.hops["asml"] == 2
    assert all(e.src_id in sub.hops and e.dst_id in sub.hops for e in sub.edges)
    assert "asml" not in any_kb.neighbourhood("nvda", hops=1).hops
    with pytest.raises(NotFoundError):
        any_kb.neighbourhood("nope", hops=1)


def test_edges_between_and_market_state(any_kb: KnowledgeBase) -> None:
    edges = any_kb.edges_between(["nvda", "tsmc", "asml"])
    assert [e.edge_id for e in edges] == ["nvda>tsmc:supplier", "tsmc>asml:supplier"]
    states = any_kb.market_state(["tsmc", "nvda"])
    assert [s.entity_id for s in states] == ["tsmc", "nvda"]
    with pytest.raises(NotFoundError):
        any_kb.market_state(["nvda", "nope"])
    assert any_kb.theme_vol_daily() > 0


def test_upsert_supersedes_current_version_and_keeps_history(any_kb: KnowledgeBase) -> None:
    old = any_kb.edges_between(["nvda", "tsmc"])[0]
    later = datetime(2027, 3, 1, tzinfo=UTC)
    new = old.model_copy(update={"exposure_mean": 0.2, "recorded_at": later})
    assert any_kb.upsert_edge(new) == new
    assert any_kb.edges_between(["nvda", "tsmc"]) == [new]
    assert any_kb.edges_between(["nvda", "tsmc"], as_of=date(2027, 1, 1))[0].exposure_mean == 0.12
    assert any_kb.edges_between(["nvda", "tsmc"], as_of=date(2027, 6, 1)) == [new]
    assert any_kb.edges_between(["nvda", "tsmc"], as_of=date(2024, 6, 1)) == []


def test_upsert_of_a_closed_period_keeps_the_open_version(any_kb: KnowledgeBase) -> None:
    current = any_kb.edges_between(["nvda", "tsmc"])[0]
    closed = current.model_copy(
        update={
            "exposure_mean": 0.1,
            "period": "FY2024",
            "valid_from": date(2024, 1, 1),
            "valid_to": date(2025, 1, 1),
            "recorded_at": datetime(2024, 1, 1, tzinfo=UTC),
        }
    )
    any_kb.upsert_edge(closed)
    any_kb.upsert_edge(closed.model_copy(update={"exposure_mean": 0.11}))
    assert any_kb.edges_between(["nvda", "tsmc"]) == [current]
    history = any_kb.edges_between(["nvda", "tsmc"], as_of=date(2024, 6, 1))
    assert [e.exposure_mean for e in history] == [0.11]


def test_upsert_rejects_unknown_entities(any_kb: KnowledgeBase) -> None:
    edge = any_kb.edges_between(["nvda", "tsmc"])[0]
    with pytest.raises(NotFoundError):
        any_kb.upsert_edge(edge.model_copy(update={"dst_id": "nope"}))


def test_events_and_params(any_kb: KnowledgeBase) -> None:
    events = any_kb.events(ShockClass.KEY_PERSON_DEPARTURE)
    assert len(events) == 6
    assert [e.event_date for e in events] == sorted(e.event_date for e in events)
    added = events[0].model_copy(update={"event_id": "evt_new"})
    assert any_kb.add_event(added) == added
    assert len(any_kb.events(ShockClass.KEY_PERSON_DEPARTURE)) == 7
    names = [p.name for p in any_kb.model_params()]
    assert names == sorted(names)
    assert "kappa_supplier" in names


def test_seeded_evidence_points_at_stored_text(any_kb: KnowledgeBase) -> None:
    edge = any_kb.edges_between(["nvda", "tsmc"])[0]
    [evidence] = any_kb.evidence(edge.evidence_ids)
    claim = evidence.claim
    assert any_kb.document_text(claim.doc_id)[claim.span_start : claim.span_end] == claim.quote
    assert any_kb.document(claim.doc_id) == evidence.document
    with pytest.raises(NotFoundError):
        any_kb.evidence(["clm_missing"])
    with pytest.raises(NotFoundError):
        any_kb.document_text("doc_missing")


def test_added_documents_and_claims_become_evidence(any_kb: KnowledgeBase) -> None:
    text = "A new synthetic note about Nvidia and TSMC."
    document = make_document(text)
    assert any_kb.add_document(document, text) == document
    assert any_kb.add_document(document, text) == document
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
    assert any_kb.add_claim(claim) == claim
    [evidence] = any_kb.evidence([claim.claim_id])
    assert evidence.score == pytest.approx(0.6 * 0.6 * 0.5)
    assert evidence.origin_key == origin_key(document) == "example.com:undated"
    with pytest.raises(ValidationFailed):
        any_kb.add_document(document, text + " changed")
    with pytest.raises(NotFoundError):
        any_kb.add_claim(claim.model_copy(update={"doc_id": "doc_missing"}))


def test_specs_and_snapshots_round_trip(any_kb: KnowledgeBase) -> None:
    spec = make_spec(kb=any_kb)
    any_kb.save_spec(spec)
    any_kb.save_spec(spec.model_copy(update={"spec_version": 2}))
    assert any_kb.load_spec(spec.run_id).spec_version == 2
    assert any_kb.load_spec(spec.run_id, 1) == spec
    first = make_snapshot(spec, version=1)
    any_kb.save_snapshot(first)
    any_kb.save_snapshot(first.model_copy(update={"version": 2}))
    assert any_kb.load_snapshot(spec.run_id).version == 2
    assert any_kb.load_snapshot(spec.run_id, 1) == first
    with pytest.raises(NotFoundError):
        any_kb.load_spec("run_missing")
    with pytest.raises(NotFoundError):
        any_kb.load_snapshot(spec.run_id, 9)
    with pytest.raises(NotFoundError):
        any_kb.load_snapshot("run_missing")


def test_ledger_chains_hashes(any_kb: KnowledgeBase) -> None:
    assert any_kb.ledger_verify() is True
    first = any_kb.ledger_append(make_entry("run_a"))
    second = any_kb.ledger_append(make_entry("run_b"))
    assert first.seq == 1
    assert first.prev_hash == "0" * 64
    assert second.prev_hash == first.entry_hash
    assert second.ledger_id == "led_" + second.entry_hash[:12]
    assert any_kb.ledger_entries(1) == [second]
    assert any_kb.ledger_entries(10) == [second, first]
    assert any_kb.ledger_verify() is True


def test_every_read_matches_the_in_memory_reference(mini_sqlite: SqliteKB) -> None:
    reference = InMemoryKB()
    ids = [e.entity_id for e in reference.list_entities()]
    assert mini_sqlite.list_entities() == reference.list_entities()
    for entity_id in ids:
        assert mini_sqlite.get_entity(entity_id) == reference.get_entity(entity_id)
        for hops in (1, 2, 3):
            assert mini_sqlite.neighbourhood(entity_id, hops) == reference.neighbourhood(
                entity_id, hops
            )
    for as_of in (None, date(2020, 1, 1), date(2026, 6, 1)):
        assert mini_sqlite.edges_between(ids, as_of) == reference.edges_between(ids, as_of)
    assert mini_sqlite.market_state(ids) == reference.market_state(ids)
    assert mini_sqlite.theme_vol_daily() == reference.theme_vol_daily()
    for shock_class in ShockClass:
        assert mini_sqlite.events(shock_class) == reference.events(shock_class)
    assert mini_sqlite.model_params() == reference.model_params()
    for text in ("Nvidia and Micron", "TSMC", "nothing here"):
        assert mini_sqlite.resolve_entity(text) == reference.resolve_entity(text)


def test_evidence_and_documents_match_the_reference(mini_sqlite: SqliteKB) -> None:
    reference = InMemoryKB()
    data = load_mini_kb()
    for stored in data.documents:
        doc_id = stored.document.doc_id
        assert mini_sqlite.document(doc_id) == reference.document(doc_id)
        assert mini_sqlite.document_text(doc_id) == reference.document_text(doc_id)
    ids = [e.evidence_id for e in data.evidence]
    mine = mini_sqlite.evidence(ids)
    theirs = reference.evidence(ids)
    assert [e.claim for e in mine] == [e.claim for e in theirs]
    assert [e.document for e in mine] == [e.document for e in theirs]
    assert [e.origin_key for e in mine] == [e.origin_key for e in theirs]
