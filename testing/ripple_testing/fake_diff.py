from ripple_contracts.enums import DiffField
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import (
    DiffItem,
    NodeSeries,
    ScenarioSpec,
    Slot,
    Snapshot,
    TextTemplate,
)

MEDIAN_THRESHOLD = 0.3
MEDIAN_WIDTH_SHARE = 0.03
RANGE_THRESHOLD = 0.2


def _width(node: NodeSeries) -> float:
    return node.effect.p90[-1] - node.effect.p10[-1]


def _inputs(slot: Slot) -> tuple[object, object, object]:
    return slot.dist, slot.analogues, slot.policy


def changed_slot_ids(previous_spec: ScenarioSpec, current_spec: ScenarioSpec) -> list[str]:
    before = {s.slot_id: _inputs(s) for s in previous_spec.slots}
    return [
        s.slot_id
        for s in current_spec.slots
        if s.slot_id in before and before[s.slot_id] != _inputs(s)
    ]


def _cause_slot(node: NodeSeries, changed: list[str]) -> str | None:
    ids = [str(d.slot_id) for d in node.drivers if d.slot_id is not None]
    driven = [slot_id for slot_id in ids if slot_id in changed]
    return next(iter([*driven, *changed]), None)


def _item(
    node: NodeSeries, field: DiffField, before: float, after: float, changed: list[str]
) -> DiffItem:
    return DiffItem(
        entity_id=node.entity_id,
        field=field,
        before=before,
        after=after,
        cause_slot_id=_cause_slot(node, changed),
        cause=TextTemplate(text=f"{node.short_name} {field.value} changed."),
    )


def _node_changes(old: NodeSeries, new: NodeSeries, changed: list[str]) -> list[DiffItem]:
    items = []
    threshold = max(MEDIAN_THRESHOLD, MEDIAN_WIDTH_SHARE * _width(new))
    if abs(new.effect.p50[-1] - old.effect.p50[-1]) > threshold:
        items.append(_item(new, DiffField.MEDIAN, old.effect.p50[-1], new.effect.p50[-1], changed))
    before, after = _width(old), _width(new)
    if before > 0.0 and abs(after - before) / before > RANGE_THRESHOLD:
        items.append(_item(new, DiffField.RANGE, before, after, changed))
    if old.rank != new.rank:
        items.append(_item(new, DiffField.RANK, float(old.rank), float(new.rank), changed))
    return items


def _check_pair(spec: ScenarioSpec, snapshot: Snapshot) -> None:
    if snapshot.spec_hash != spec.input_hash:
        raise ValidationFailed(f"snapshot {snapshot.snapshot_id} was not simulated from this spec")


def diff_snapshots(
    previous_spec: ScenarioSpec,
    previous: Snapshot,
    current_spec: ScenarioSpec,
    current: Snapshot,
) -> list[DiffItem]:
    _check_pair(previous_spec, previous)
    _check_pair(current_spec, current)
    if previous_spec.input_hash == current_spec.input_hash:
        return []
    changed = changed_slot_ids(previous_spec, current_spec)
    old_nodes = {n.entity_id: n for n in previous.nodes}
    return [
        item
        for node in current.nodes
        if node.entity_id in old_nodes
        for item in _node_changes(old_nodes[node.entity_id], node, changed)
    ]
