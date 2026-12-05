from dataclasses import dataclass

from ripple_contracts.models import Driver, ScenarioSpec, Slot
from ripple_contracts.results import Contribution
from ripple_engine.ids import ANALOGUES, exposure_slot, policy_slot
from ripple_engine.quantiles import round_one

THEME_LABEL = "The whole AI-chip trade moving together"
THEME_CONFIDENCE = 0.6
MAX_DRIVERS = 4
LINK_LABEL = "Link to the shocked company"
ANALOGUE_LABEL = "Past comparable events"


@dataclass(frozen=True)
class Term:
    slot_id: str | None
    label: str
    value: float
    confidence: float
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class NodeDrivers:
    drivers: list[Driver]
    confidence: float


def _slot_term(slot: Slot | None, label: str, value: float) -> Term:
    if slot is None:
        return Term(None, label, value, THEME_CONFIDENCE, ())
    return Term(slot.slot_id, label, value, slot.confidence, tuple(slot.evidence_ids))


def _link_label(spec: ScenarioSpec, slot: Slot | None, entity_id: str, via_id: str) -> str:
    base = slot.label if slot is not None else LINK_LABEL
    if via_id == entity_id:
        return base
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    return f"Through {names[via_id]}: {base[:1].lower()}{base[1:]}"


def term(spec: ScenarioSpec, entity_id: str, found: Contribution) -> Term:
    slots = {s.slot_id: s for s in spec.slots}
    if found.source == "theme":
        return Term(None, THEME_LABEL, found.value, THEME_CONFIDENCE, ())
    if found.source == "analogues":
        slot = slots.get(ANALOGUES)
        return _slot_term(slot, slot.label if slot is not None else ANALOGUE_LABEL, found.value)
    if found.source == "player":
        player = spec.players[0]
        slot = slots.get(policy_slot(player.player_id))
        return _slot_term(slot, slot.label if slot is not None else player.name, found.value)
    slot = slots.get(exposure_slot(str(found.edge_id)))
    label = _link_label(spec, slot, entity_id, str(found.via_id))
    return _slot_term(slot, label, found.value)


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
    analogue = next((s for s in spec.slots if s.slot_id == ANALOGUES), None)
    fallback = analogue.confidence if analogue is not None else THEME_CONFIDENCE
    return summarise([term(spec, entity_id, c) for c in found], fallback)


def confidence_level(confidence: float) -> int:
    if confidence >= 0.75:
        return 3
    if confidence >= 0.45:
        return 2
    return 1
