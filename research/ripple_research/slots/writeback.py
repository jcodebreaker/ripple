from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from ripple_contracts.dists import Bernoulli, Beta
from ripple_contracts.enums import EdgeChange, EdgeType, ExposureBasis
from ripple_contracts.errors import RippleError
from ripple_contracts.models import PIPELINE_VERSION, Edge, EdgeUpdated, Evidence, RunError, Slot
from ripple_contracts.refs import EdgeId, EdgeSlot
from ripple_research.errors import InvalidSlotError, error_code
from ripple_research.slotref import edge_ref
from ripple_research.slots.merge import best_exposure
from ripple_research.slots.pools import current_edge
from ripple_research.state.context import RunContext

MOVE_EPSILON = 1e-9
COMPARED_EXCLUDED = frozenset({"recorded_at"})


@dataclass(frozen=True)
class EdgeFill:
    edge: EdgeId
    exposure: Slot | None
    exists: Slot | None
    pool: Sequence[Evidence]


def _filled[T: (Beta, Bernoulli)](slot: Slot | None, kind: type[T]) -> T | None:
    if slot is None or slot.dist is None:
        return None
    if not isinstance(slot.dist, kind):
        raise InvalidSlotError(f"{slot.slot_id} holds a {slot.dist.kind} distribution")
    return slot.dist


def _exposure_update(fill: EdgeFill) -> dict[str, object]:
    best = best_exposure(fill.pool)
    if fill.edge.type is not EdgeType.SUPPLIER or best is None:
        return {}
    exposure = _filled(fill.exposure, Beta)
    if exposure is None:
        return {}
    claim, document = best.claim, best.document
    return {
        "exposure_mean": claim.value,
        "exposure_n_eff": exposure.params.n_eff,
        "exposure_basis": ExposureBasis.DISCLOSED,
        "inferred": False,
        "period": claim.period or str(document.published_at or claim.created_at.date()),
        "tier": document.tier,
        "valid_from": document.published_at or claim.created_at.date(),
    }


def updated_edge(edge: Edge, fill: EdgeFill, now: datetime) -> Edge:
    update: dict[str, object] = {"recorded_at": now, "pipeline_version": PIPELINE_VERSION}
    ids = {*edge.evidence_ids, *(e.evidence_id for e in fill.pool)}
    update["evidence_ids"] = sorted(ids)
    levels = [s.confidence for s in (fill.exposure, fill.exists) if s is not None]
    exposure = _exposure_update(fill)
    moved = exposure.get("period") not in (None, edge.period)
    update["confidence"] = max(levels) if moved else max([edge.confidence, *levels])
    exists = _filled(fill.exists, Bernoulli)
    if exists is not None:
        update["p_exists"] = exists.params.p
    update.update(exposure)
    return Edge.model_validate({**edge.model_dump(), **update})


def same_version(current: Edge, candidate: Edge) -> bool:
    return current.model_dump(exclude=set(COMPARED_EXCLUDED)) == candidate.model_dump(
        exclude=set(COMPARED_EXCLUDED)
    )


def change_of(current: Edge, candidate: Edge) -> tuple[EdgeChange, float | None]:
    if abs(candidate.exposure_mean - current.exposure_mean) > MOVE_EPSILON:
        return EdgeChange.REVISED, current.exposure_mean
    return EdgeChange.CONFIRMED, None


def edge_fills(
    filled: Mapping[str, Slot], pools: Mapping[str, Sequence[Evidence]]
) -> list[EdgeFill]:
    refs: dict[str, EdgeId] = {}
    for slot_id in filled:
        ref = edge_ref(slot_id)
        if ref is not None and ref.field in ("exposure", "exists"):
            refs.setdefault(str(ref.edge), ref.edge)
    return [
        EdgeFill(
            edge=refs[edge_id],
            exposure=filled.get(str(EdgeSlot(refs[edge_id], "exposure"))),
            exists=filled.get(str(EdgeSlot(refs[edge_id], "exists"))),
            pool=pools.get(edge_id, ()),
        )
        for edge_id in sorted(refs)
    ]


def _refuse(context: RunContext, fill: EdgeFill, error: RippleError) -> set[str]:
    message = f"edge {fill.edge} was not written: {error}"
    context.log.emit(RunError(code=error_code(error), message=message, recoverable=True))
    return {s.slot_id for s in (fill.exposure, fill.exists) if s is not None}


def write_back(
    context: RunContext, filled: Mapping[str, Slot], pools: Mapping[str, Sequence[Evidence]]
) -> tuple[list[Edge], set[str]]:
    edges: list[Edge] = []
    refused: set[str] = set()
    for fill in edge_fills(filled, pools):
        edge = current_edge(context, fill.edge)
        if edge is None:
            continue
        candidate = updated_edge(edge, fill, context.clock.now())
        if same_version(edge, candidate):
            edges.append(edge)
            continue
        change, previous = change_of(edge, candidate)
        try:
            stored = context.kb.upsert_edge(candidate)
        except RippleError as error:
            refused |= _refuse(context, fill, error)
            continue
        context.log.emit(EdgeUpdated(edge=stored, change=change, previous_exposure_mean=previous))
        edges.append(stored)
    return edges, refused
