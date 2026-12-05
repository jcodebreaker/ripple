from collections.abc import Iterable, Sequence
from datetime import date

from ripple_contracts.enums import DistKind, SlotKind, SlotStatus
from ripple_contracts.models import Dist, Edge, Slot
from ripple_research.slotref import edge_ref


def _dist(slot: Slot, edge: Edge) -> Dist:
    if slot.kind == SlotKind.EDGE_EXPOSURE:
        params = {"mean": edge.exposure_mean, "n_eff": edge.exposure_n_eff}
        return Dist(kind=DistKind.BETA, params=params)
    if slot.kind == SlotKind.EDGE_SIGN:
        return Dist(kind=DistKind.BERNOULLI, params={"p": edge.sign_prior})
    return Dist(kind=DistKind.BERNOULLI, params={"p": edge.p_exists})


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


def refresh_edge_slots(slots: Sequence[Slot], edges: Iterable[Edge], as_of: date) -> list[Slot]:
    by_edge = {e.edge_id: e for e in edges}
    refreshed: list[Slot] = []
    for slot in slots:
        ref = edge_ref(slot.slot_id)
        edge = by_edge.get(ref.edge_id) if ref is not None else None
        refreshed.append(slot if edge is None else derived_slot(slot, edge, as_of))
    return refreshed
