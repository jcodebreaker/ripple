import re
from dataclasses import dataclass

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Slot

EDGE_SLOT = re.compile(r"^edge:(([a-z0-9_]+)>([a-z0-9_]+):(supplier|customer|rival)):(\w+)$")


@dataclass(frozen=True)
class EdgeRef:
    edge_id: str
    src_id: str
    dst_id: str
    type: EdgeType
    suffix: str

    def slot_id(self, suffix: str) -> str:
        return f"edge:{self.edge_id}:{suffix}"


def edge_ref(slot_id: str) -> EdgeRef | None:
    match = EDGE_SLOT.match(slot_id)
    if match is None:
        return None
    return EdgeRef(match[1], match[2], match[3], EdgeType(match[4]), match[5])


def slot_entity_ids(slot: Slot, hub_id: str) -> tuple[str, ...]:
    ref = edge_ref(slot.slot_id)
    if ref is not None:
        return (ref.src_id, ref.dst_id)
    return (hub_id,)
