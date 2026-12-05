from datetime import datetime

from ripple_contracts.dists import Bernoulli, BernoulliParams, Beta, BetaParams, Dist
from ripple_contracts.enums import (
    AgentRole,
    AgentState,
    DistKind,
    EdgeChange,
    SlotKind,
    SlotStatus,
    VerifierResult,
)
from ripple_contracts.hashing import claim_id as contract_claim_id
from ripple_contracts.models import (
    Edge,
    EdgeUpdated,
    Evidence,
    EvidenceAdded,
    Slot,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import EdgeField, EdgeSlot, parse_slot_ref
from ripple_testing.app.fixture_steps import Agent, Round, slot_status

FOUND_SCORE = 0.855
REVISION_FACTOR = 1.25
REJECT_REASON = "The number in the quote does not match the value the extractor read."


def raised_confidence(confidence: float) -> float:
    return round(1.0 - (1.0 - confidence) * (1.0 - FOUND_SCORE), 6)


def rejected_copy(evidence: Evidence, slot_id: str) -> Evidence:
    claim = evidence.claim
    span = (claim.span_start, claim.span_end)
    claim_id = contract_claim_id(claim.doc_id, span, slot_id, claim.quote)
    wrong = round((claim.value or 0.0) + 0.05, 4)
    bad = claim.model_copy(
        update={"claim_id": claim_id, "value": wrong, "verifier_result": VerifierResult.FAILED}
    )
    return evidence.model_copy(
        update={"evidence_id": claim_id, "claim": bad, "match": 0.0, "score": 0.0}
    )


def _edge_of(round_: Round, slot: Slot) -> Edge | None:
    ref = parse_slot_ref(slot.slot_id)
    if not isinstance(ref, EdgeSlot) or ref.field != "exposure":
        return None
    return next((e for e in round_.spec.edges if e.edge_id == str(ref.edge)), None)


def _updated_edge(edge: Edge, revise: bool, now: datetime) -> tuple[Edge, EdgeChange]:
    confidence = raised_confidence(edge.confidence)
    mean = (
        round(min(1.0, edge.exposure_mean * REVISION_FACTOR), 4) if revise else edge.exposure_mean
    )
    change = EdgeChange.REVISED if revise else EdgeChange.CONFIRMED
    updated = edge.model_copy(
        update={
            "confidence": confidence,
            "exposure_mean": mean,
            "exposure_n_eff": round(2.0 + 60.0 * confidence, 3),
            "p_exists": max(edge.p_exists, confidence),
            "inferred": False,
            "recorded_at": now,
            "superseded_at": None,
        }
    )
    return updated, change


def _filled_slots(round_: Round, edge: Edge) -> list[Slot]:
    exposure = Beta(
        kind=DistKind.BETA, params=BetaParams(mean=edge.exposure_mean, n_eff=edge.exposure_n_eff)
    )
    exists = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.p_exists))
    filled = []
    pairs: tuple[tuple[EdgeField, Dist], ...] = (("exposure", exposure), ("exists", exists))
    for suffix, dist in pairs:
        slot = round_.slot(str(EdgeSlot(edge.ref, suffix)))
        if slot is not None:
            filled.append(
                slot.model_copy(
                    update={
                        "dist": dist,
                        "confidence": edge.confidence,
                        "n_eff": edge.exposure_n_eff,
                        "status": SlotStatus.FILLED,
                        "evidence_ids": list(edge.evidence_ids),
                    }
                )
            )
    return filled


def _research_slot(
    round_: Round, slot: Slot, kb: KnowledgeBase, revise: bool, now: datetime
) -> list[Slot]:
    edge = _edge_of(round_, slot)
    if edge is None:
        return []
    found = kb.evidence(list(edge.evidence_ids))
    for evidence in found:
        round_.add(0.5, EvidenceAdded(slot_id=slot.slot_id, evidence=evidence, accepted=True))
    if revise and found:
        rejected = rejected_copy(found[0], slot.slot_id)
        round_.add(
            0.4,
            EvidenceAdded(
                slot_id=slot.slot_id, evidence=rejected, accepted=False, reason=REJECT_REASON
            ),
        )
    if not found:
        return []
    updated, change = _updated_edge(edge, revise, now)
    previous = edge.exposure_mean if change == EdgeChange.REVISED else None
    round_.add(0.3, EdgeUpdated(edge=updated, change=change, previous_exposure_mean=previous))
    edges = [updated if e.edge_id == edge.edge_id else e for e in round_.spec.edges]
    round_.spec = round_.spec.model_copy(update={"edges": edges})
    return _filled_slots(round_, updated)


def run_link_researcher(
    round_: Round, agent: Agent, kb: KnowledgeBase, now: datetime, first: bool
) -> None:
    owned = [s for s in round_.spec.slots if s.slot_id in agent.slot_ids]
    round_.add(0.4, agent.status(AgentState.STARTED, "Looking for filings that size these links"))
    round_.add(0.2, slot_status(owned, SlotStatus.RESEARCHING))
    round_.add(0.8, agent.status(AgentState.SEARCHING, "Searching annual filings", 1))
    round_.add(0.8, agent.status(AgentState.READING, "Reading the filing passages it found", 2))
    filled: list[Slot] = []
    for index, slot in enumerate(owned):
        filled.extend(_research_slot(round_, slot, kb, first and index == 0, now))
    round_.replace_slots(filled)
    round_.searches += 2
    unfilled = [
        s.model_copy(update={"status": SlotStatus.UNFILLED})
        for s in owned
        if s.slot_id not in {f.slot_id for f in filled}
    ]
    round_.replace_slots(unfilled)
    round_.add(0.3, slot_status(filled + unfilled))
    detail = f"Checked {len(owned)} links" if owned else "Nothing to check"
    round_.add(0.3, agent.status(AgentState.DONE, detail, 2))


def link_agents(open_slots: list[Slot], round_number: int, count: int) -> list[Agent]:
    exposure = [s for s in open_slots if s.kind == SlotKind.EDGE_EXPOSURE]
    agents = []
    for index in range(count):
        owned = [s.slot_id for s in exposure[index::count]]
        if owned:
            agents.append(
                Agent(
                    agent_id=f"link_researcher:{round_number}:{index}",
                    role=AgentRole.LINK_RESEARCHER,
                    round=round_number,
                    slot_ids=owned,
                )
            )
    return agents
