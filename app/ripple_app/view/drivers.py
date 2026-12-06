from dataclasses import dataclass

from ripple_contracts.models import Driver, ScenarioSpec, Slot
from ripple_contracts.refs import ANALOGUES, THEME_GAIN, EdgeField, EdgeSlot, PolicySlot, SlotRef
from ripple_contracts.results import AnalogueTerm, Contribution, LinkTerm, PlayerTerm, ThemeTerm
from ripple_engine import round_one

THEME_LABEL = "The whole AI-chip trade moving together"
THEME_CONFIDENCE = 0.6
MAX_DRIVERS = 4
ANALOGUE_LABEL = "Past comparable events"
JUDGED_FIELDS: tuple[EdgeField, ...] = ("gain", "reach")


@dataclass(frozen=True)
class Term:
    slot_id: SlotRef | None
    label: str
    value: float
    confidence: float
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class NodeDrivers:
    drivers: list[Driver]
    confidence: float


def _slot_term(ref: SlotRef, slot: Slot | None, label: str, value: float) -> Term:
    if slot is None:
        return Term(None, label, value, THEME_CONFIDENCE, ())
    return Term(ref, label, value, slot.confidence, tuple(slot.evidence_ids))


def _link_label(spec: ScenarioSpec, slot: Slot, entity_id: str, via_id: str) -> str:
    if via_id == entity_id:
        return slot.label
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    return f"Through {names[via_id]}: {slot.label[:1].lower()}{slot.label[1:]}"


def _link_term(spec: ScenarioSpec, slots: dict[str, Slot], found: LinkTerm, entity_id: str) -> Term:
    exposure = slots[str(EdgeSlot(found.edge, "exposure"))]
    label = _link_label(spec, exposure, entity_id, found.via_id)
    judged = [
        EdgeSlot(found.edge, f) for f in JUDGED_FIELDS if str(EdgeSlot(found.edge, f)) in slots
    ]
    if not judged:
        return _slot_term(EdgeSlot(found.edge, "exposure"), exposure, label, found.value)
    cited = slots[str(judged[0])]
    evidence = tuple(dict.fromkeys([*exposure.evidence_ids, *cited.evidence_ids]))
    return Term(judged[0], label, found.value, exposure.confidence, evidence)


def term(spec: ScenarioSpec, entity_id: str, found: Contribution) -> Term:
    slots = {s.slot_id: s for s in spec.slots}
    ref: SlotRef
    match found:
        case ThemeTerm():
            ref = THEME_GAIN
            slot = slots.get(str(ref))
            label = THEME_LABEL
        case AnalogueTerm():
            ref = ANALOGUES
            slot = slots.get(str(ref))
            label = slot.label if slot is not None else ANALOGUE_LABEL
        case PlayerTerm():
            player = spec.players[0]
            ref = PolicySlot(player.player_id)
            slot = slots.get(str(ref))
            label = slot.label if slot is not None else player.name
        case LinkTerm():
            return _link_term(spec, slots, found, entity_id)
    return _slot_term(ref, slot, label, found.value)


def summarise(terms: list[Term], fallback: float) -> NodeDrivers:
    total = sum(abs(t.value) for t in terms)
    if total <= 0.0:
        return NodeDrivers(drivers=[], confidence=fallback)
    ranked = sorted(terms, key=lambda t: (-abs(t.value), t.label))[:MAX_DRIVERS]
    ranked = [t for t in ranked if abs(t.value) > 0.0]
    shares = [abs(t.value) / total for t in ranked]
    confidence = sum(s * t.confidence for s, t in zip(shares, ranked, strict=True)) / sum(shares)
    drivers = [
        Driver(
            slot_id=t.slot_id, label=t.label, share=round_one(s), evidence_ids=list(t.evidence_ids)
        )
        for s, t in zip(shares, ranked, strict=True)
    ]
    return NodeDrivers(drivers=drivers, confidence=round_one(min(1.0, max(0.0, confidence))))


def node_drivers(spec: ScenarioSpec, entity_id: str, found: list[Contribution]) -> NodeDrivers:
    analogue = next((s for s in spec.slots if s.slot_id == str(ANALOGUES)), None)
    fallback = analogue.confidence if analogue is not None else THEME_CONFIDENCE
    return summarise([term(spec, entity_id, c) for c in found], fallback)


def confidence_level(confidence: float) -> int:
    if confidence >= 0.75:
        return 3
    if confidence >= 0.45:
        return 2
    return 1
