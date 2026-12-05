import math
from dataclasses import dataclass

from ripple_contracts.enums import DistKind, EdgeType, ShockClass
from ripple_contracts.models import Dist, Edge, ScenarioSpec, Shock, Slot, SpecNode

KEY_PERSON_HUB_MOVE = -6.0
SPEND_CUT_HUB_MOVE = -1.5
KAPPA_REV = 1.5
HOP_DECAY = 0.5
REFERENCE_CUT = 0.2


@dataclass(frozen=True)
class NodeFinal:
    node: SpecNode
    via: Edge | None
    final: float
    confidence: float


def dist_mean(dist: Dist) -> float:
    p = dist.params
    match dist.kind:
        case DistKind.POINT:
            return p["value"]
        case DistKind.BETA:
            return p["mean"]
        case DistKind.BERNOULLI:
            return p["p"]
        case DistKind.LOGNORMAL:
            return p["median"] * math.exp(p["sigma"] ** 2 / 2.0)
        case DistKind.NORMAL | DistKind.STUDENT_T:
            return p["mu"]


def slot_mean(slots: dict[str, Slot], slot_id: str, default: float) -> float:
    slot = slots.get(slot_id)
    if slot is None or slot.dist is None:
        return default
    return dist_mean(slot.dist)


def _magnitude(shock: Shock, slots: dict[str, Slot]) -> float:
    return slot_mean(slots, "shock:magnitude", shock.magnitude or 0.0)


def hub_terms(shock: Shock, slots: dict[str, Slot]) -> tuple[float, float]:
    kept = 1.0 - slot_mean(slots, "shock:priced_in", shock.priced_in_prior)
    if shock.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        move = KEY_PERSON_HUB_MOVE * kept
        return move, move
    magnitude = _magnitude(shock, slots)
    scale = 0.0 if magnitude == 0.0 else min(3.0, max(0.25, magnitude / REFERENCE_CUT))
    return SPEND_CUT_HUB_MOVE * scale * kept, -magnitude * 100.0 * KAPPA_REV * kept


def edge_weight(edge: Edge, slots: dict[str, Slot]) -> float:
    prefix = f"edge:{edge.edge_id}"
    exposure = slot_mean(slots, f"{prefix}:exposure", edge.exposure_mean)
    exists = slot_mean(slots, f"{prefix}:exists", edge.p_exists)
    sign = 1.0
    if edge.type == EdgeType.RIVAL:
        sign = 2.0 * slot_mean(slots, f"{prefix}:sign", edge.sign_prior) - 1.0
    return sign * exposure * exists


def _via_edge(spec: ScenarioSpec, node: SpecNode) -> Edge | None:
    candidates = [
        e for e in spec.edges if e.src_id == node.via_id and e.dst_id == node.entity.entity_id
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda e: (e.p_exists * math.sqrt(e.exposure_mean), e.edge_id))


def node_finals(spec: ScenarioSpec) -> list[NodeFinal]:
    slots = {s.slot_id: s for s in spec.slots}
    hub_move, impulse = hub_terms(spec.shock, slots)
    analogue_confidence = slots["shock:analogues"].confidence
    finals: dict[str, float] = {}
    out = []
    for node in sorted(spec.nodes, key=lambda n: (n.hop, n.entity.entity_id)):
        via = _via_edge(spec, node)
        if via is None:
            final, confidence = (hub_move if node.hop == 0 else 0.0), analogue_confidence
        else:
            parent = impulse if node.hop == 1 else finals.get(via.src_id, 0.0) * HOP_DECAY
            final = parent * edge_weight(via, slots)
            confidence = slots[f"edge:{via.edge_id}:exposure"].confidence
        finals[node.entity.entity_id] = final
        out.append(NodeFinal(node=node, via=via, final=final, confidence=confidence))
    return out
