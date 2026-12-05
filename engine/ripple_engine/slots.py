from datetime import date

from ripple_contracts.enums import DistKind, EdgeType, ShockClass, SlotKind, SlotStatus
from ripple_contracts.models import AnalogueSet, Dist, Edge, EventRecord, Shock, Slot
from ripple_engine.ids import (
    ANALOGUES,
    MAGNITUDE,
    PRICED_IN,
    exists_slot,
    exposure_slot,
    sign_slot,
)

PRICED_IN_N_EFF = 10.0
PRICED_IN_CONFIDENCE = 0.3
ASSUMED_CONFIDENCE = 0.3
ANALOGUE_SATURATION = 30.0
EXPOSURE_LABELS = {
    EdgeType.SUPPLIER: "Share of {dst} sales from {src}",
    EdgeType.CUSTOMER: "Share of {dst} purchases from {src}",
    EdgeType.RIVAL: "Product overlap of {dst} with {src}",
}
ANALOGUE_LABELS = {
    ShockClass.KEY_PERSON_DEPARTURE: "Past departures of company leaders",
    ShockClass.CUSTOMER_SPEND_CUT: "Past spending cuts by big buyers",
}


def _edge_slot(
    edge: Edge, slot_id: str, kind: SlotKind, label: str, dist: Dist, as_of: date
) -> Slot:
    return Slot(
        slot_id=slot_id,
        kind=kind,
        subject_id=edge.dst_id,
        label=label,
        dist=dist,
        confidence=edge.confidence,
        n_eff=edge.exposure_n_eff,
        status=SlotStatus.KB,
        evidence_ids=list(edge.evidence_ids),
        age_days=max(0, (as_of - edge.recorded_at.date()).days),
    )


def edge_slots(edge: Edge, names: dict[str, str], as_of: date) -> list[Slot]:
    src, dst = names[edge.src_id], names[edge.dst_id]
    exposure = Dist(
        kind=DistKind.BETA, params={"mean": edge.exposure_mean, "n_eff": edge.exposure_n_eff}
    )
    exists = Dist(kind=DistKind.BERNOULLI, params={"p": edge.p_exists})
    label = EXPOSURE_LABELS[edge.type].format(src=src, dst=dst)
    slots = [
        _edge_slot(
            edge, exposure_slot(edge.edge_id), SlotKind.EDGE_EXPOSURE, label, exposure, as_of
        ),
        _edge_slot(
            edge,
            exists_slot(edge.edge_id),
            SlotKind.EDGE_EXISTS,
            f"Whether {src} and {dst} are linked",
            exists,
            as_of,
        ),
    ]
    if edge.type == EdgeType.RIVAL:
        sign = Dist(kind=DistKind.BERNOULLI, params={"p": edge.sign_prior})
        label = f"Whether {dst} moves with {src}"
        slots.append(
            _edge_slot(edge, sign_slot(edge.edge_id), SlotKind.EDGE_SIGN, label, sign, as_of)
        )
    return slots


def priced_in_slot(shock: Shock) -> Slot:
    return Slot(
        slot_id=PRICED_IN,
        kind=SlotKind.PRICED_IN,
        subject_id=shock.target_id,
        label="How much the market already expects",
        dist=Dist(
            kind=DistKind.BETA, params={"mean": shock.priced_in_prior, "n_eff": PRICED_IN_N_EFF}
        ),
        confidence=PRICED_IN_CONFIDENCE,
        n_eff=PRICED_IN_N_EFF,
        status=SlotStatus.KB,
    )


def magnitude_slot(shock: Shock, fallback: float) -> Slot:
    stated = shock.magnitude is not None
    value = shock.magnitude if shock.magnitude is not None else fallback
    return Slot(
        slot_id=MAGNITUDE,
        kind=SlotKind.SHOCK_MAGNITUDE,
        subject_id=shock.target_id,
        label="Size of the spending cut" if stated else "Size of the spending cut (assumed)",
        dist=Dist(kind=DistKind.POINT, params={"value": value}),
        confidence=1.0 if stated else ASSUMED_CONFIDENCE,
        n_eff=1.0,
        status=SlotStatus.KB,
    )


def analogue_slot(shock: Shock, events: list[EventRecord]) -> Slot:
    return Slot(
        slot_id=ANALOGUES,
        kind=SlotKind.ANALOGUE_SET,
        subject_id=shock.target_id,
        label=ANALOGUE_LABELS[shock.shock_class],
        analogues=AnalogueSet(event_ids=[e.event_id for e in events]),
        confidence=min(1.0, len(events) / ANALOGUE_SATURATION),
        n_eff=float(len(events)),
        status=SlotStatus.KB,
    )


def shock_slots(shock: Shock, events: list[EventRecord], m_ref: float) -> list[Slot]:
    slots = [priced_in_slot(shock)]
    if shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        slots.append(magnitude_slot(shock, m_ref))
    slots.append(analogue_slot(shock, events))
    return slots
