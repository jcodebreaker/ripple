from ripple_contracts.enums import DiffField
from ripple_contracts.models import DiffItem, NodeSeries, Snapshot, TextTemplate

MEDIAN_THRESHOLD = 0.3
RANGE_THRESHOLD = 0.2


def _width(node: NodeSeries) -> float:
    return node.effect.p90[-1] - node.effect.p10[-1]


def _item(node: NodeSeries, field: DiffField, before: float, after: float) -> DiffItem:
    cause_slot = node.drivers[0].slot_id if node.drivers else None
    return DiffItem(
        entity_id=node.entity_id,
        field=field,
        before=before,
        after=after,
        cause_slot_id=cause_slot,
        cause=TextTemplate(text=f"{node.short_name} {field.value} changed."),
    )


def _node_changes(old: NodeSeries, new: NodeSeries) -> list[DiffItem]:
    items = []
    if abs(new.effect.p50[-1] - old.effect.p50[-1]) > MEDIAN_THRESHOLD:
        items.append(_item(new, DiffField.MEDIAN, old.effect.p50[-1], new.effect.p50[-1]))
    before, after = _width(old), _width(new)
    if before > 0.0 and abs(after - before) / before > RANGE_THRESHOLD:
        items.append(_item(new, DiffField.RANGE, before, after))
    if old.rank != new.rank:
        items.append(_item(new, DiffField.RANK, float(old.rank), float(new.rank)))
    return items


def diff_snapshots(previous: Snapshot, current: Snapshot) -> list[DiffItem]:
    old_nodes = {n.entity_id: n for n in previous.nodes}
    return [
        item
        for node in current.nodes
        if node.entity_id in old_nodes
        for item in _node_changes(old_nodes[node.entity_id], node)
    ]
