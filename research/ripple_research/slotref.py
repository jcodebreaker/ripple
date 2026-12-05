from ripple_contracts.models import Slot
from ripple_contracts.refs import EdgeSlot, parse_slot_ref
from ripple_research.errors import InvalidSlotError


def edge_ref(slot_id: str) -> EdgeSlot | None:
    ref = parse_slot_ref(slot_id)
    if ref is None:
        raise InvalidSlotError(f"{slot_id!r} is not a slot id")
    return ref if isinstance(ref, EdgeSlot) else None


def slot_entity_ids(slot: Slot, hub_id: str) -> tuple[str, ...]:
    ref = edge_ref(slot.slot_id)
    if ref is not None:
        return (ref.edge.src_id, ref.edge.dst_id)
    return (hub_id,)
