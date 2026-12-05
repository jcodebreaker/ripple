from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from ripple_contracts.models import Edge

SESSION_ZONE = ZoneInfo("America/New_York")
SESSION_OPEN = time(9, 30)


def session_open(day: date) -> datetime:
    return datetime.combine(day, SESSION_OPEN, SESSION_ZONE)


def is_visible(edge: Edge, as_of: date | None) -> bool:
    if as_of is None:
        return edge.superseded_at is None and edge.valid_to is None
    cutoff = session_open(as_of)
    known = edge.recorded_at < cutoff and (
        edge.superseded_at is None or edge.superseded_at >= cutoff
    )
    valid = edge.valid_from <= as_of and (edge.valid_to is None or edge.valid_to > as_of)
    return known and valid


def is_replaced_by(existing: Edge, incoming: Edge) -> bool:
    if existing.edge_id != incoming.edge_id or existing.superseded_at is not None:
        return False
    if incoming.valid_to is None:
        return existing.valid_to is None
    return existing.valid_from == incoming.valid_from


def same_content(stored: Edge, incoming: Edge) -> bool:
    left = stored.model_dump(exclude={"superseded_at", "evidence_ids"})
    right = incoming.model_dump(exclude={"superseded_at", "evidence_ids"})
    return left == right and set(stored.evidence_ids) == set(incoming.evidence_ids)
