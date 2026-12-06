import pytest

from ripple_app.view.diff import (
    FALLBACK_REASON,
    Change,
    Finals,
    diff,
    finals,
    node_changes,
    published,
)
from ripple_contracts.dists import Beta
from ripple_contracts.enums import DiffField, Stage
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_contracts.refs import PRICED_IN
from ripple_engine.errors import InvalidSpecError
from ripple_engine.sensitivity.diff import replay
from ripple_engine.spec.build import with_hash
from ripple_testing import make_snapshot
from ripple_testing.engine import beta, point, set_slot


def made(medians: dict[str, float], widths: dict[str, float]) -> Finals:
    order = sorted(medians, key=lambda k: -abs(medians[k]))
    return Finals(median=medians, width=widths, rank={k: i + 1 for i, k in enumerate(order)})


def changes(before: Finals, after: Finals) -> list[Change]:
    return node_changes("a", before, after)


def test_near_tied_swap_gives_no_rank_item() -> None:
    widths = {"a": 1.0, "b": 1.0}
    before = made({"a": -1.0, "b": -0.98}, widths)
    after = made({"a": -0.98, "b": -1.0}, widths)
    assert before.rank["a"] != after.rank["a"]
    assert changes(before, after) == []


def test_swap_across_a_real_gap_gives_a_rank_item() -> None:
    widths = {"a": 1.0, "b": 1.0}
    before = made({"a": -1.0, "b": -0.8}, widths)
    after = made({"a": -0.8, "b": -1.0}, widths)
    assert changes(before, after) == [Change("a", DiffField.RANK, "b")]


@pytest.mark.parametrize(("ratio", "expected"), [(1.15, False), (0.75, True)])
def test_range_items_need_a_twenty_percent_change(ratio: float, expected: bool) -> None:
    before = made({"a": -1.0}, {"a": 4.0})
    after = made({"a": -1.0}, {"a": 4.0 * ratio})
    found = [c.field for c in changes(before, after)]
    assert found == ([DiffField.RANGE] if expected else [])


def test_small_share_of_the_change_is_not_named(any_spec: ScenarioSpec) -> None:
    slot = next(s for s in any_spec.slots if s.slot_id == str(PRICED_IN))
    assert isinstance(slot.dist, Beta)
    stronger = point(1.6)
    params = [
        p.model_copy(update={"dist": stronger}) if p.name == "kappa_supplier" else p
        for p in any_spec.params
    ]
    changed = with_hash(any_spec.model_copy(update={"params": params}))
    nudged = beta(slot.dist.params.mean + 0.01, slot.dist.params.n_eff)
    changed = set_slot(changed, PRICED_IN, nudged)
    first = make_snapshot(any_spec, Stage.V0, 0, 2000)
    second = make_snapshot(changed, Stage.V1, 1, 2000, first)
    found = diff(any_spec, first, changed, second)
    items = [i for i in found if i.field != DiffField.RANK]
    assert items
    assert all(i.cause_slot_id is None for i in items)
    assert all(i.cause.text.endswith(f": {FALLBACK_REASON}.") for i in items)


def tampered_specs(spec: ScenarioSpec) -> list[ScenarioSpec]:
    node = spec.nodes[1]
    louder = node.state.model_copy(update={"vol_ewma_annual": node.state.vol_ewma_annual * 2})
    nodes = [node.model_copy(update={"state": louder}), *spec.nodes[2:]]
    event = spec.events[0]
    reactions = [r.model_copy(update={"z": r.z + 1.0}) for r in event.reactions]
    events = [event.model_copy(update={"reactions": reactions}), *spec.events[1:]]
    return [
        spec.model_copy(update={"nodes": [spec.nodes[0], *nodes]}),
        spec.model_copy(update={"events": events}),
    ]


def test_tampered_spec_with_its_old_hash_is_rejected(
    cut_spec: ScenarioSpec, cut_snapshot: Snapshot
) -> None:
    changed = set_slot(cut_spec, PRICED_IN, beta(0.3, 10.0))
    later = make_snapshot(changed, Stage.V1, 1, 200)
    for tampered in tampered_specs(cut_spec):
        with pytest.raises(InvalidSpecError, match="input hash"):
            diff(cut_spec, cut_snapshot, tampered, cut_snapshot)
        with pytest.raises(InvalidSpecError, match="input hash"):
            diff(tampered, cut_snapshot, cut_spec, cut_snapshot)
        with pytest.raises(InvalidSpecError, match="input hash"):
            diff(tampered, cut_snapshot, changed, later)
    for tampered in tampered_specs(changed):
        with pytest.raises(InvalidSpecError, match="input hash"):
            diff(cut_spec, cut_snapshot, tampered, later)


def test_snapshot_and_diff_round_the_same_way(
    any_spec: ScenarioSpec, cut_snapshot: Snapshot, key_snapshot: Snapshot
) -> None:
    snapshot = next(s for s in (cut_snapshot, key_snapshot) if s.spec_hash == any_spec.input_hash)
    found = replay(any_spec, snapshot.seed, snapshot.n_runs)
    assert finals(found, any_spec.shock.target_id) == published(snapshot)
