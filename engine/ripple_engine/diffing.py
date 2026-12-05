from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import DiffField
from ripple_contracts.models import DiffItem, ScenarioSpec, Slot, Snapshot
from ripple_engine import dists
from ripple_engine.errors import InvalidSpecError
from ripple_engine.model import Model, compile_model
from ripple_engine.paths import final_effect
from ripple_engine.quantiles import range_width, rounded
from ripple_engine.sampling import Draws, Streams, draw, redraw
from ripple_engine.simulation import run
from ripple_engine.snapshot import ranks
from ripple_engine.spec_builder import verify_hash
from ripple_engine.texts import literal, template

MEDIAN_THRESHOLD = 0.3
MEDIAN_WIDTH_SHARE = 0.03
RANGE_THRESHOLD = 0.2
GAP_THRESHOLD = 0.1
CAUSE_RUNS = 500
CAUSE_SHARE = 0.25
FALLBACK_REASON = "model inputs were updated"
FIELD_ORDER = (DiffField.MEDIAN, DiffField.RANGE, DiffField.RANK)


@dataclass(frozen=True)
class Finals:
    median: dict[str, float]
    width: dict[str, float]
    rank: dict[str, int]

    def value(self, field: DiffField, entity_id: str) -> float:
        if field == DiffField.MEDIAN:
            return self.median[entity_id]
        if field == DiffField.RANGE:
            return self.width[entity_id]
        return float(self.rank[entity_id])

    def gap(self, first: str, second: str) -> float:
        return abs(self.median[first]) - abs(self.median[second])


@dataclass(frozen=True)
class Change:
    entity_id: str
    field: DiffField
    partner: str | None


def simulated(spec: ScenarioSpec, seed: int, n_runs: int) -> Finals:
    model = compile_model(spec)
    return summary(model, draw(model, Streams(seed), n_runs))


def summary(model: Model, draws: Draws) -> Finals:
    final = final_effect(model, run(model, draws))
    low, mid, high = (rounded(v) for v in np.quantile(final, [0.10, 0.50, 0.90], axis=0))
    ids = model.layout.node_ids
    return Finals(
        median=dict(zip(ids, mid, strict=True)),
        width={k: range_width(lo, hi) for k, lo, hi in zip(ids, low, high, strict=True)},
        rank=ranks(ids, model.layout.hub, mid),
    )


def published(snapshot: Snapshot) -> Finals:
    return Finals(
        median={n.entity_id: n.effect.p50[-1] for n in snapshot.nodes},
        width={
            n.entity_id: range_width(n.effect.p10[-1], n.effect.p90[-1]) for n in snapshot.nodes
        },
        rank={n.entity_id: n.rank for n in snapshot.nodes},
    )


def _partner(entity_id: str, before: Finals, after: Finals) -> str | None:
    best: tuple[str | None, float] = (None, 0.0)
    for other in sorted(after.rank):
        if other == entity_id or other not in before.rank:
            continue
        was = before.rank[entity_id] < before.rank[other]
        now = after.rank[entity_id] < after.rank[other]
        move = abs(after.gap(entity_id, other) - before.gap(entity_id, other))
        if was != now and move > GAP_THRESHOLD and move > best[1]:
            best = (other, move)
    return best[0]


def node_changes(entity_id: str, before: Finals, after: Finals) -> list[Change]:
    found = []
    shift = after.median[entity_id] - before.median[entity_id]
    if abs(shift) > max(MEDIAN_THRESHOLD, MEDIAN_WIDTH_SHARE * after.width[entity_id]):
        found.append(Change(entity_id, DiffField.MEDIAN, None))
    old, new = before.width[entity_id], after.width[entity_id]
    if old > 0.0 and abs(new - old) / old > RANGE_THRESHOLD:
        found.append(Change(entity_id, DiffField.RANGE, None))
    if before.rank[entity_id] != after.rank[entity_id]:
        partner = _partner(entity_id, before, after)
        if partner is not None:
            found.append(Change(entity_id, DiffField.RANK, partner))
    return found


def _agrees(change: Change, shown: tuple[Finals, Finals], matched: tuple[Finals, Finals]) -> bool:
    k, field = change.entity_id, change.field
    screen = shown[1].value(field, k) - shown[0].value(field, k)
    model = matched[1].value(field, k) - matched[0].value(field, k)
    return bool(np.sign(screen) == np.sign(model))


def changed_slots(previous: ScenarioSpec, current: ScenarioSpec) -> dict[str, tuple[Slot, Slot]]:
    before = {s.slot_id: s for s in previous.slots}
    return {
        s.slot_id: (before[s.slot_id], s)
        for s in sorted(current.slots, key=lambda s: s.slot_id)
        if s.slot_id in before
        and (before[s.slot_id].dist, before[s.slot_id].analogues, before[s.slot_id].policy)
        != (s.dist, s.analogues, s.policy)
    }


def reverted(spec: ScenarioSpec, slot: Slot) -> ScenarioSpec:
    slots = [slot if s.slot_id == slot.slot_id else s for s in spec.slots]
    return spec.model_copy(update={"slots": slots})


def contribution(change: Change, base: Finals, other: Finals) -> float:
    k = change.entity_id
    if change.partner is not None:
        return abs(base.gap(k, change.partner) - other.gap(k, change.partner))
    return abs(base.value(change.field, k) - other.value(change.field, k))


def cause_slots(
    changes: list[Change],
    specs: tuple[ScenarioSpec, ScenarioSpec],
    seed: int,
    candidates: list[Slot],
) -> list[str | None]:
    if not candidates:
        return [None] * len(changes)
    previous_spec, current_spec = specs
    streams = Streams(seed)
    model = compile_model(current_spec)
    draws = draw(model, streams, CAUSE_RUNS)
    base = summary(model, draws)
    whole = simulated(previous_spec, seed, CAUSE_RUNS)
    passes = []
    for slot in candidates:
        other = compile_model(reverted(current_spec, slot))
        passes.append((slot.slot_id, summary(other, redraw(draws, other, streams, slot.slot_id))))
    named: list[str | None] = []
    for change in changes:
        total = contribution(change, base, whole)
        scored = sorted((-contribution(change, base, f), slot_id) for slot_id, f in passes)
        size, slot_id = -scored[0][0], scored[0][1]
        named.append(slot_id if size > 0.0 and size >= CAUSE_SHARE * total else None)
    return named


def _mean(slot: Slot) -> float | None:
    return None if slot.dist is None else dists.mean(slot.dist)


def phrase(old: Slot, new: Slot, field: DiffField, narrowed: bool) -> str:
    evidence = bool(set(new.evidence_ids) - set(old.evidence_ids))
    revised = _mean(old) != _mean(new) or old.analogues != new.analogues or old.policy != new.policy
    fallback = "revised" if revised else "updated"
    if field == DiffField.RANGE:
        if narrowed and evidence:
            return "confirmed by new evidence"
        if narrowed and new.n_eff > old.n_eff:
            return "better supported"
        if not narrowed and new.n_eff < old.n_eff:
            return "less certain"
        return fallback
    if revised:
        return "revised"
    if evidence:
        return "confirmed by new evidence"
    if new.n_eff != old.n_eff:
        return "better supported" if new.n_eff > old.n_eff else "less certain"
    return fallback


def headline(name: str, field: DiffField, before: float, after: float) -> str:
    if field == DiffField.RANGE:
        return f"{name} range {'narrowed' if after < before else 'widened'}"
    if field == DiffField.RANK:
        return f"{name} moved {'up' if after < before else 'down'} the ranking"
    return f"{name} expected move {'deepened' if abs(after) > abs(before) else 'eased'}"


def _item(
    change: Change, values: tuple[float, float], name: str, cause: tuple[Slot, Slot] | None
) -> DiffItem:
    before, after = values
    reason = FALLBACK_REASON
    if cause is not None:
        old, new = cause
        label = literal(f"{new.label[:1].lower()}{new.label[1:]}")
        reason = f"{label} {phrase(old, new, change.field, after < before)}"
    return DiffItem(
        entity_id=change.entity_id,
        field=change.field,
        before=before,
        after=after,
        cause_slot_id=None if cause is None else cause[1].slot_id,
        cause=template(f"{headline(name, change.field, before, after)}: {reason}."),
    )


def check_pair(spec: ScenarioSpec, snapshot: Snapshot) -> None:
    if snapshot.spec_hash != spec.input_hash:
        raise InvalidSpecError(f"snapshot {snapshot.snapshot_id} was not simulated from this spec")


def _detect(
    previous: Snapshot, current: Snapshot, matched: Finals
) -> tuple[list[Change], Finals, Finals]:
    before, after = published(previous), published(current)
    found: list[Change] = []
    for node in sorted(current.nodes, key=lambda n: n.rank):
        k = node.entity_id
        if k not in before.rank or k not in matched.rank:
            continue
        changes = sorted(node_changes(k, matched, after), key=lambda c: FIELD_ORDER.index(c.field))
        found.extend(c for c in changes if _agrees(c, (before, after), (matched, after)))
    return found, before, after


def diff(
    previous_spec: ScenarioSpec,
    previous: Snapshot,
    current_spec: ScenarioSpec,
    current: Snapshot,
) -> list[DiffItem]:
    check_pair(previous_spec, previous)
    check_pair(current_spec, current)
    verify_hash(previous_spec)
    if current_spec != previous_spec:
        verify_hash(current_spec)
    if previous_spec.input_hash == current_spec.input_hash:
        return []
    matched = simulated(previous_spec, current.seed, current.n_runs)
    changes, before, after = _detect(previous, current, matched)
    slots = changed_slots(previous_spec, current_spec)
    old_slots = [old for old, _ in slots.values()]
    causes = (
        cause_slots(changes, (previous_spec, current_spec), current.seed, old_slots)
        if changes
        else []
    )
    names = {n.entity_id: literal(n.short_name) for n in current.nodes}
    return [
        _item(
            change,
            (
                before.value(change.field, change.entity_id),
                after.value(change.field, change.entity_id),
            ),
            names[change.entity_id],
            None if slot_id is None else slots[slot_id],
        )
        for change, slot_id in zip(changes, causes, strict=True)
    ]
