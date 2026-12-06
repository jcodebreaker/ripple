from collections.abc import Iterable, Mapping, Sequence

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Edge, Evidence, Slot
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import EDGE_FIELDS, EdgeId, EdgeSlot
from ripple_research.slotref import edge_ref
from ripple_research.slots.merge import evidence_pool
from ripple_research.state.context import RunContext
from ripple_research.verify.as_of import as_of_cut


def known_evidence(kb: KnowledgeBase, ids: Iterable[str]) -> list[Evidence]:
    found: list[Evidence] = []
    for evidence_id in sorted(set(ids)):
        try:
            found.extend(kb.evidence([evidence_id]))
        except NotFoundError:
            continue
    return found


def stored_evidence(kb: KnowledgeBase, evidence: Evidence) -> Evidence:
    try:
        return kb.evidence([evidence.evidence_id])[0]
    except NotFoundError:
        kb.add_claim(evidence.claim)
        return evidence


def current_edge(context: RunContext, ref: EdgeId) -> Edge | None:
    found = [e for e in context.kb.edges_between([ref.src_id, ref.dst_id]) if e.ref == ref]
    if found:
        return found[0]
    return next((e for e in context.working_spec().edges if e.ref == ref), None)


def _linked_ids(context: RunContext, ref: EdgeId, slots: Mapping[str, Slot]) -> set[str]:
    edge = current_edge(context, ref)
    ids = set(edge.evidence_ids) if edge is not None else set()
    for field in EDGE_FIELDS:
        slot = slots.get(str(EdgeSlot(ref, field)))
        if slot is not None:
            ids.update(slot.evidence_ids)
    return ids


def edge_pools(
    context: RunContext, slot_ids: Iterable[str], new: Mapping[str, Sequence[Evidence]]
) -> dict[str, list[Evidence]]:
    slots = context.slots()
    cut = as_of_cut(context)
    refs = {str(r.edge): r.edge for s in slot_ids if (r := edge_ref(s)) is not None}
    pools: dict[str, list[Evidence]] = {}
    for edge_id, ref in sorted(refs.items()):
        fresh = [
            e
            for slot_id, items in new.items()
            if (r := edge_ref(slot_id)) is not None and str(r.edge) == edge_id
            for e in items
        ]
        old = known_evidence(context.kb, _linked_ids(context, ref, slots))
        pools[edge_id] = evidence_pool([e for e in old if cut.admits(e)], fresh)
    return pools
