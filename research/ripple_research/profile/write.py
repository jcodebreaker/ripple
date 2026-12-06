import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ripple_contracts.enums import ChangeSubject, GraphOp, ReviewStatus
from ripple_contracts.models import Edge
from ripple_contracts.profile import (
    GraphChange,
    ProfileFact,
    ReviewItem,
    same_fact,
    version_key,
)
from ripple_contracts.protocols import FilingIndex, FilingSource, KnowledgeBase, ProfileStore
from ripple_research.profile.facts import Read
from ripple_research.profile.reconcile import AUTO_OPS, Action


@dataclass(frozen=True)
class ProfileServices:
    kb: KnowledgeBase
    store: ProfileStore
    filings: FilingSource
    index: FilingIndex
    now: Callable[[], datetime]


def current_fact(store: ProfileStore, fact_id: str) -> ProfileFact | None:
    open_ = [f for f in store.fact_history(fact_id) if f.superseded_at is None]
    return next((f for f in reversed(open_) if f.valid_to is None), None)


def current_edge(kb: KnowledgeBase, edge_id: str, src_id: str, dst_id: str) -> Edge | None:
    return next((e for e in kb.edges_between([src_id, dst_id]) if e.edge_id == edge_id), None)


def store_fact(services: ProfileServices, fact: ProfileFact, trigger: str) -> ProfileFact | None:
    previous = current_fact(services.store, fact.fact_id)
    if previous is not None and same_fact(previous, fact):
        return None
    services.store.upsert_fact(fact)
    services.store.append_change(
        GraphChange(
            at=fact.recorded_at,
            subject_kind=ChangeSubject.FACT,
            subject_id=fact.fact_id,
            op=GraphOp.CREATED if previous is None else GraphOp.VALUE_UPDATED,
            rule_id="F1",
            from_version=None if previous is None else version_key(previous),
            to_version=version_key(fact),
            trigger=trigger,
            evidence_ids=list(fact.evidence_ids),
            fact_ids=[fact.fact_id],
        )
    )
    return fact


def store_read(services: ProfileServices, read: Read, trigger: str) -> ProfileFact | None:
    for claim in read.claims:
        services.kb.add_claim(claim)
    return store_fact(services, read.fact, trigger)


def review_reason(action: Action) -> str | None:
    previous = action.previous
    if previous is not None and previous.review_status == ReviewStatus.HUMAN_VERIFIED:
        return "a person verified this link, so changes wait for review"
    if action.review is not None:
        return action.review
    if action.op not in AUTO_OPS:
        return f"{action.op.value} changes wait for review"
    return None


def queue_review(services: ProfileServices, action: Action, trigger: str, reason: str) -> str:
    edge = action.edge
    key = f"{edge.edge_id}|{action.op.value}|{action.rule_id}|{trigger}|{action.fact_ids}"
    services.store.add_review(
        ReviewItem(
            item_id="rev_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
            kind=action.op.value,
            subject_id=edge.edge_id,
            reason=f"{reason}: {action.note}",
            evidence_ids=list(edge.evidence_ids),
            created_at=services.now(),
        )
    )
    return edge.edge_id


def apply_action(services: ProfileServices, action: Action, trigger: str) -> Edge:
    stored = services.kb.upsert_edge(action.edge)
    services.store.append_change(
        GraphChange(
            at=stored.recorded_at,
            subject_kind=ChangeSubject.EDGE,
            subject_id=stored.edge_id,
            op=action.op,
            rule_id=action.rule_id,
            from_version=None if action.previous is None else version_key(action.previous),
            to_version=version_key(stored),
            trigger=trigger,
            evidence_ids=list(stored.evidence_ids),
            fact_ids=list(action.fact_ids),
            note=action.note,
        )
    )
    return stored
