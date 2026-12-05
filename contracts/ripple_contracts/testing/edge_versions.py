from datetime import date

from ripple_contracts.models import Edge


def is_visible(edge: Edge, as_of: date | None) -> bool:
    if as_of is None:
        return edge.superseded_at is None and edge.valid_to is None
    known = edge.recorded_at.date() <= as_of and (
        edge.superseded_at is None or edge.superseded_at.date() > as_of
    )
    valid = edge.valid_from <= as_of and (edge.valid_to is None or edge.valid_to > as_of)
    return known and valid


def is_replaced_by(existing: Edge, incoming: Edge) -> bool:
    if existing.edge_id != incoming.edge_id or existing.superseded_at is not None:
        return False
    if incoming.valid_to is None:
        return existing.valid_to is None
    return existing.valid_from == incoming.valid_from
