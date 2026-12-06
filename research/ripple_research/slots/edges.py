from collections.abc import Iterable, Sequence
from datetime import date

from ripple_contracts.dists import Bernoulli, BernoulliParams, Beta, BetaParams, Dist
from ripple_contracts.enums import AgentRole, DistKind, SlotKind, SlotStatus
from ripple_contracts.models import Edge, Slot
from ripple_research.slotref import edge_ref


def _dist(slot: Slot, edge: Edge) -> Dist:
    if slot.kind == SlotKind.EDGE_EXPOSURE:
        return Beta(
            kind=DistKind.BETA,
            params=BetaParams(mean=edge.exposure_mean, n_eff=edge.exposure_n_eff),
        )
    if slot.kind == SlotKind.EDGE_SIGN:
        return Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.sign_prior))
    return Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.p_exists))


def derived_slot(slot: Slot, edge: Edge, as_of: date) -> Slot:
    age = max(0, (as_of - edge.recorded_at.date()).days)
    if slot.status == SlotStatus.FILLED:
        update: dict[str, object] = {"age_days": age}
        if slot.kind != SlotKind.EDGE_EXPOSURE:
            update["n_eff"] = edge.exposure_n_eff
        return slot.model_copy(update=update)
    return slot.model_copy(
        update={
            "dist": _dist(slot, edge),
            "confidence": edge.confidence,
            "n_eff": edge.exposure_n_eff,
            "evidence_ids": list(edge.evidence_ids),
            "age_days": age,
        }
    )


JUDGE_OWNER = AgentRole.LINK_JUDGE.value
JUDGE_KINDS = frozenset({SlotKind.EDGE_REACH, SlotKind.EDGE_GAIN})


def judge_owned(slot: Slot) -> bool:
    return slot.owner == JUDGE_OWNER or slot.kind in JUDGE_KINDS


def refresh_edge_slots(slots: Sequence[Slot], edges: Iterable[Edge], as_of: date) -> list[Slot]:
    by_edge = {e.edge_id: e for e in edges}
    refreshed: list[Slot] = []
    for slot in slots:
        ref = edge_ref(slot.slot_id)
        edge = by_edge.get(str(ref.edge)) if ref is not None else None
        if edge is None or judge_owned(slot):
            refreshed.append(slot)
        else:
            refreshed.append(derived_slot(slot, edge, as_of))
    return refreshed
