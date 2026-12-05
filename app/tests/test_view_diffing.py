import itertools

import pytest

from ripple_app.view.diff import FALLBACK_REASON, changed_slots, diff, phrase, published
from ripple_contracts.dists import Bernoulli, BernoulliParams
from ripple_contracts.enums import DiffField, DistKind, EdgeType, Stage
from ripple_contracts.models import DiffItem, Edge, ScenarioSpec, Snapshot
from ripple_contracts.refs import MAGNITUDE, PRICED_IN, EdgeSlot, PolicySlot, SlotRef
from ripple_engine.errors import InvalidSpecError
from ripple_engine.spec_builder import with_hash
from ripple_testing import make_snapshot
from ripple_testing.engine import beta, point, set_slot

RUNS = 2000


def pair(before: ScenarioSpec, after: ScenarioSpec) -> tuple[Snapshot, Snapshot, list[DiffItem]]:
    first = make_snapshot(before, Stage.V0, 0, RUNS)
    second = make_snapshot(after, Stage.V1, 1, RUNS, first)
    return first, second, diff(before, first, after, second)


def hub_edge(spec: ScenarioSpec, kind: EdgeType) -> Edge:
    return next(e for e in spec.edges if e.src_id == spec.shock.target_id and e.type == kind)


def downstream(spec: ScenarioSpec, start: str) -> set[str]:
    found, frontier = {start}, [start]
    while frontier:
        node = frontier.pop()
        for e in spec.edges:
            if e.src_id == node and e.dst_id not in found:
                found.add(e.dst_id)
                frontier.append(e.dst_id)
    return found


def policy_change(spec: ScenarioSpec) -> ScenarioSpec:
    ref = PolicySlot(spec.players[0].player_id)
    slot = next(s for s in spec.slots if s.slot_id == str(ref))
    assert slot.policy is not None
    rows = [r.model_copy(update={"probs": [0.1, 0.8, 0.1]}) for r in slot.policy.rows]
    policy = slot.policy.model_copy(update={"rows": rows})
    return set_slot(spec, ref, None, policy=policy)


def assert_consistent(first: Snapshot, second: Snapshot, items: list[DiffItem]) -> None:
    before, after = published(first), published(second)
    for item in items:
        assert item.before == before.value(item.field, item.entity_id)
        assert item.after == after.value(item.field, item.entity_id)
        assert item.after != item.before
    ranks = {n.entity_id: n.rank for n in second.nodes}
    order = [
        (ranks[i.entity_id], [DiffField.MEDIAN, DiffField.RANGE, DiffField.RANK].index(i.field))
        for i in items
    ]
    assert order == sorted(order)


def test_same_spec_never_reports_noise(any_spec: ScenarioSpec) -> None:
    plan = itertools.islice(itertools.cycle(itertools.product(Stage, (RUNS, 10_000))), 21)
    shots = [make_snapshot(any_spec, stage, v, n) for v, (stage, n) in enumerate(plan)]
    assert len({s.seed for s in shots}) == 6
    for first, second in itertools.combinations(shots, 2):
        assert diff(any_spec, first, any_spec, second) == []


def test_no_items_for_nodes_the_change_cannot_reach(any_spec: ScenarioSpec) -> None:
    edge = hub_edge(any_spec, EdgeType.SUPPLIER)
    changed = set_slot(
        any_spec,
        EdgeSlot(edge.ref, "exposure"),
        beta(min(0.9, 2.5 * edge.exposure_mean), edge.exposure_n_eff),
    )
    first, second, items = pair(any_spec, changed)
    reach = downstream(any_spec, edge.dst_id)
    assert any(i.entity_id in reach for i in items)
    assert all(i.entity_id in reach for i in items if i.field != DiffField.RANK)
    assert_consistent(first, second, items)


def test_narrower_range_names_the_slot(cut_spec: ScenarioSpec) -> None:
    edge = next(e for e in cut_spec.edges if e.edge_id == "msft>anet:supplier")
    ref = EdgeSlot(edge.ref, "exposure")
    loose = set_slot(cut_spec, ref, beta(edge.exposure_mean, 1.0), n_eff=1.0)
    first, second, items = pair(loose, cut_spec)
    found = [i for i in items if i.entity_id == "anet" and i.field == DiffField.RANGE]
    assert len(found) == 1
    assert found[0].after < found[0].before
    assert found[0].cause_slot_id == str(ref)
    assert (
        found[0].cause.text
        == "Arista range narrowed: share of Arista sales from Microsoft better supported."
    )
    assert found[0].cause.refs == []
    assert all(n.rank_prev is not None for n in second.nodes)
    assert_consistent(first, second, items)


def family_changes(
    key: ScenarioSpec, cut: ScenarioSpec
) -> list[tuple[ScenarioSpec, ScenarioSpec, SlotRef]]:
    supplier = hub_edge(key, EdgeType.SUPPLIER)
    rival = hub_edge(key, EdgeType.RIVAL)
    bernoulli = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.3))
    flipped = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.05))
    exposure, exists = EdgeSlot(supplier.ref, "exposure"), EdgeSlot(supplier.ref, "exists")
    sign = EdgeSlot(rival.ref, "sign")
    return [
        (key, set_slot(key, PRICED_IN, beta(0.4, 10.0)), PRICED_IN),
        (cut, set_slot(cut, MAGNITUDE, point(0.4)), MAGNITUDE),
        (key, set_slot(key, exposure, beta(0.4, 30.0)), exposure),
        (key, set_slot(key, exists, bernoulli), exists),
        (key, set_slot(key, sign, flipped), sign),
        (cut, policy_change(cut), PolicySlot(cut.players[0].player_id)),
    ]


@pytest.mark.parametrize("case", range(6))
def test_every_slot_family_is_named(
    key_spec: ScenarioSpec, cut_spec: ScenarioSpec, case: int
) -> None:
    before, after, ref = family_changes(key_spec, cut_spec)[case]
    slot_id = str(ref)
    assert list(changed_slots(before, after)) == [slot_id]
    first, second, items = pair(before, after)
    assert items
    assert all(i.cause_slot_id == slot_id for i in items)
    assert all(FALLBACK_REASON not in i.cause.text for i in items)
    assert_consistent(first, second, items)


def test_two_changes_are_told_apart(key_spec: ScenarioSpec) -> None:
    changed = key_spec
    slots: dict[str, SlotRef] = {}
    for dst in ("mu", "tsmc"):
        edge = next(e for e in key_spec.edges if e.edge_id == f"nvda>{dst}:supplier")
        slots[dst] = EdgeSlot(edge.ref, "exposure")
        changed = set_slot(
            changed, slots[dst], beta(min(0.9, 3.0 * edge.exposure_mean), edge.exposure_n_eff)
        )
    first, second, items = pair(key_spec, changed)
    own = [i for i in items if i.entity_id in slots and i.field != DiffField.RANK]
    assert {i.entity_id for i in own} == {"mu", "tsmc"}
    assert all(i.cause_slot_id == str(slots[i.entity_id]) for i in own)
    assert_consistent(first, second, items)


def test_repeated_diff_gives_the_same_items(key_spec: ScenarioSpec) -> None:
    changed = set_slot(key_spec, PRICED_IN, beta(0.3, 10.0))
    first, second, items = pair(key_spec, changed)
    assert diff(key_spec, first, changed, second) == items


def test_mismatched_specs_are_rejected(key_spec: ScenarioSpec, cut_spec: ScenarioSpec) -> None:
    first = make_snapshot(key_spec, Stage.V0, 0, 100)
    second = make_snapshot(cut_spec, Stage.V1, 1, 100)
    with pytest.raises(InvalidSpecError):
        diff(key_spec, first, key_spec, second)
    with pytest.raises(InvalidSpecError):
        diff(cut_spec, first, cut_spec, second)
    tampered = cut_spec.model_copy(update={"slots": cut_spec.slots[1:]})
    with pytest.raises(InvalidSpecError):
        diff(key_spec, first, tampered, second)


def test_phrases_follow_the_measured_direction(key_spec: ScenarioSpec) -> None:
    old = next(s for s in key_spec.slots if s.slot_id.endswith(":exposure"))
    looser = old.model_copy(update={"n_eff": old.n_eff / 2})
    tighter = old.model_copy(update={"n_eff": old.n_eff * 2})
    sourced = old.model_copy(update={"evidence_ids": [*old.evidence_ids, "clm_new"]})
    assert phrase(old, looser, DiffField.RANGE, narrowed=True) == "updated"
    assert phrase(old, looser, DiffField.RANGE, narrowed=False) == "less certain"
    assert phrase(old, tighter, DiffField.RANGE, narrowed=False) == "updated"
    assert phrase(old, tighter, DiffField.RANGE, narrowed=True) == "better supported"
    assert phrase(old, sourced, DiffField.RANGE, narrowed=True) == "confirmed by new evidence"
    assert phrase(old, sourced, DiffField.MEDIAN, narrowed=False) == "confirmed by new evidence"
    assert phrase(old, looser, DiffField.MEDIAN, narrowed=False) == "less certain"
    assert phrase(old, tighter, DiffField.RANK, narrowed=False) == "better supported"
    assert phrase(old, old, DiffField.MEDIAN, narrowed=False) == "updated"
    moved = point(0.5)
    assert (
        phrase(old, old.model_copy(update={"dist": moved}), DiffField.RANGE, narrowed=True)
        == "revised"
    )


def test_unnamed_cause_reads_as_inputs_updated(key_spec: ScenarioSpec) -> None:
    weaker = point(0.1)
    params = [
        p.model_copy(update={"dist": weaker}) if p.name == "kappa_supplier" else p
        for p in key_spec.params
    ]
    changed = with_hash(key_spec.model_copy(update={"params": params}))
    first, second, items = pair(key_spec, changed)
    assert items
    assert all(i.cause_slot_id is None for i in items)
    assert all(i.cause.text.endswith(f": {FALLBACK_REASON}.") for i in items)
    assert_consistent(first, second, items)
