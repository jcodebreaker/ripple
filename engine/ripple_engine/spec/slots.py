from datetime import date

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Beta,
    BetaParams,
    Dist,
    Point,
    PointParams,
)
from ripple_contracts.enums import DistKind, SlotKind, SlotStatus
from ripple_contracts.models import AnalogueSet, Edge, EventRecord, Shock, Slot
from ripple_contracts.refs import ANALOGUES, MAGNITUDE, PRICED_IN, EdgeSlot
from ripple_contracts.registry import LinkKind, Template
from ripple_engine.params.registry import link_kind
from ripple_engine.params.wording import Wording

PRICED_IN_N_EFF = 10.0
PRICED_IN_CONFIDENCE = 0.3
ASSUMED_CONFIDENCE = 0.3
ANALOGUE_SATURATION = 30.0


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


def edge_slots(
    edge: Edge, names: dict[str, str], as_of: date, kinds: tuple[LinkKind, ...], words: Wording
) -> list[Slot]:
    src, dst = names[edge.src_id], names[edge.dst_id]
    exposure = Beta(
        kind=DistKind.BETA, params=BetaParams(mean=edge.exposure_mean, n_eff=edge.exposure_n_eff)
    )
    exists = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.p_exists))
    label = words.exposure[edge.type].format(src=src, dst=dst)
    slots = [
        _edge_slot(
            edge,
            str(EdgeSlot(edge.ref, "exposure")),
            SlotKind.EDGE_EXPOSURE,
            label,
            exposure,
            as_of,
        ),
        _edge_slot(
            edge,
            str(EdgeSlot(edge.ref, "exists")),
            SlotKind.EDGE_EXISTS,
            words.exists.format(src=src, dst=dst),
            exists,
            as_of,
        ),
    ]
    if link_kind(kinds, edge.type).sign == "from_input":
        sign = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.sign_prior))
        label = words.sign.format(src=src, dst=dst)
        slots.append(
            _edge_slot(
                edge, str(EdgeSlot(edge.ref, "sign")), SlotKind.EDGE_SIGN, label, sign, as_of
            )
        )
    return slots


def priced_in_slot(shock: Shock, label: str) -> Slot:
    return Slot(
        slot_id=str(PRICED_IN),
        kind=SlotKind.PRICED_IN,
        subject_id=shock.target_id,
        label=label,
        dist=Beta(
            kind=DistKind.BETA, params=BetaParams(mean=shock.priced_in_prior, n_eff=PRICED_IN_N_EFF)
        ),
        confidence=PRICED_IN_CONFIDENCE,
        n_eff=PRICED_IN_N_EFF,
        status=SlotStatus.KB,
    )


def magnitude_slot(shock: Shock, fallback: float, label: str, assumed: str) -> Slot:
    stated = shock.magnitude is not None
    value = shock.magnitude if shock.magnitude is not None else fallback
    return Slot(
        slot_id=str(MAGNITUDE),
        kind=SlotKind.SHOCK_MAGNITUDE,
        subject_id=shock.target_id,
        label=label if stated else assumed.format(label=label),
        dist=Point(kind=DistKind.POINT, params=PointParams(value=value)),
        confidence=1.0 if stated else ASSUMED_CONFIDENCE,
        n_eff=1.0,
        status=SlotStatus.KB,
    )


def analogue_slot(shock: Shock, events: list[EventRecord], label: str) -> Slot:
    return Slot(
        slot_id=str(ANALOGUES),
        kind=SlotKind.ANALOGUE_SET,
        subject_id=shock.target_id,
        label=label,
        analogues=AnalogueSet(event_ids=[e.event_id for e in events]),
        confidence=min(1.0, len(events) / ANALOGUE_SATURATION),
        n_eff=float(len(events)),
        status=SlotStatus.KB,
    )


def shock_slots(
    shock: Shock, events: list[EventRecord], m_ref: float, template: Template, words: Wording
) -> list[Slot]:
    wording = words.templates[template.id]
    slots = [priced_in_slot(shock, words.priced_in)]
    if template.size == "relative" and wording.magnitude is not None:
        slots.append(magnitude_slot(shock, m_ref, wording.magnitude, words.assumed))
    slots.append(analogue_slot(shock, events, wording.analogues))
    return slots
