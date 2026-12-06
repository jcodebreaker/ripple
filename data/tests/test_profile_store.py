from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from ripple_contracts.enums import (
    ChangeSubject,
    ClaimUnit,
    FactBasis,
    GraphOp,
    ProfileState,
    SlotKind,
)
from ripple_contracts.errors import NotFoundError
from ripple_contracts.profile import GraphChange, ProfileFact, ProfileStatus, ReviewItem, fact_id
from ripple_contracts.protocols import ProfileStore
from ripple_data.kb.store import SqliteKB
from ripple_testing.data import load_mini_into
from ripple_testing.fake_profiles import InMemoryProfileStore
from ripple_testing.mini_kb import load_mini_kb

T0 = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProfileStore]:
    if request.param == "memory":
        yield InMemoryProfileStore()
        return
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    yield kb.profiles
    kb.close()


def sector(label: str, recorded_at: datetime, valid_from: date) -> ProfileFact:
    return ProfileFact(
        fact_id=fact_id("nvda", SlotKind.PROFILE_SECTOR, "sic", ""),
        entity_id="nvda",
        kind=SlotKind.PROFILE_SECTOR,
        key="sic",
        object_name=None,
        derivation=label,
        unit=ClaimUnit.TEXT,
        basis=FactBasis.CURATED,
        confidence=0.98,
        valid_from=valid_from,
        recorded_at=recorded_at,
        pipeline_version="p1",
    )


def test_reads_as_of_an_earlier_moment_ignore_later_writes(store: ProfileStore) -> None:
    first = store.upsert_fact(sector("3674", T0, date(2026, 1, 1)))
    later = T0 + timedelta(days=60)
    store.upsert_fact(sector("3672", later, date(2027, 2, 1)))
    between = T0 + timedelta(days=30)
    assert [f.derivation for f in store.facts("nvda", between)] == ["3674"]
    assert [f.derivation for f in store.facts("nvda", later + timedelta(days=1))] == ["3672"]
    assert [f.derivation for f in store.facts(None)] == ["3672"]
    history = store.fact_history(first.fact_id)
    assert [f.superseded_at for f in history] == [later, None]
    assert store.facts("nvda", T0) == []


def test_status_seen_filings_and_review_queue(store: ProfileStore) -> None:
    assert store.status("nvda") is None
    store.set_status(ProfileStatus(entity_id="nvda", state=ProfileState.FRESH, last_built_at=T0))
    status = store.status("nvda")
    assert status is not None
    assert status.last_built_at == T0
    store.mark_filing_seen("nvda", "0001", T0)
    store.mark_filing_seen("nvda", "0001", T0)
    assert store.seen_filings("nvda") == {"0001"}
    item = ReviewItem(item_id="rev_1", kind="disputed", subject_id="e", reason="r", created_at=T0)
    store.add_review(item)
    store.add_review(item)
    assert store.reviews() == [item]


def test_change_log_is_a_hash_chain(store: ProfileStore) -> None:
    for op in (GraphOp.CREATED, GraphOp.CLOSED):
        store.append_change(
            GraphChange(
                at=T0,
                subject_kind=ChangeSubject.EDGE,
                subject_id="nvda>tsmc:supplier",
                op=op,
                rule_id="R1",
                trigger="t",
            )
        )
    store.append_change(
        GraphChange(
            at=T0,
            subject_kind=ChangeSubject.FACT,
            subject_id="pf_x",
            op=GraphOp.CREATED,
            rule_id="F1",
            trigger="t",
        )
    )
    assert [c.seq for c in store.changes("nvda>tsmc:supplier")] == [1, 2]
    assert store.changes()[2].prev_hash == store.changes()[1].entry_hash
    assert store.verify_changes()


def test_sqlite_change_log_refuses_edits_and_detects_tampering(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    change = GraphChange(
        at=T0,
        subject_kind=ChangeSubject.EDGE,
        subject_id="a",
        op=GraphOp.CREATED,
        rule_id="R1",
        trigger="t",
    )
    kb.profiles.append_change(change)
    with pytest.raises(Exception, match="append-only"):
        kb.connection.execute("UPDATE graph_change SET subject_id = 'b'")
    with pytest.raises(Exception, match="append-only"):
        kb.connection.execute(
            "INSERT OR REPLACE INTO graph_change "
            "SELECT seq, change_id, at, subject_kind, 'b', change_json, prev_hash, entry_hash "
            "FROM graph_change"
        )
    kb.connection.execute("DELETE FROM graph_change_head")
    assert not kb.profiles.verify_changes()
    kb.profiles.append_change(change)
    assert kb.profiles.verify_changes()
    kb.connection.execute("DROP TRIGGER graph_change_no_update")
    kb.connection.execute("UPDATE graph_change SET subject_id = 'b'")
    assert not kb.profiles.verify_changes()
    kb.connection.execute("UPDATE graph_change SET change_json = '{}'")
    assert not kb.profiles.verify_changes()
    with pytest.raises(NotFoundError):
        kb.profiles.upsert_fact(
            sector("3674", T0, date(2026, 1, 1)).model_copy(
                update={"evidence_ids": ["clm_missing"]}
            )
        )
    kb.close()
