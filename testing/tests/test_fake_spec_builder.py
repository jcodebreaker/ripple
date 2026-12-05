from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import DistKind, IvSource, RoleClass, ShockClass, SlotKind, Stage
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import Dist, ScenarioSpec
from ripple_testing import FakeEngine, InMemoryKB, make_shock, make_snapshot, make_spec
from ripple_testing.fake_numbers import dist_mean
from ripple_testing.mini_kb import load_mini_kb

ENGINE = FakeEngine()


@pytest.fixture(params=list(ShockClass))
def spec(request: pytest.FixtureRequest) -> ScenarioSpec:
    shock_class: ShockClass = request.param
    return make_spec(make_shock(shock_class))


def test_build_spec_shape(spec: ScenarioSpec) -> None:
    assert spec.spec_id == f"{spec.run_id}:s1"
    assert len(spec.grid) == 32
    hub = spec.nodes[0]
    assert hub.entity.entity_id == spec.shock.target_id
    assert hub.via_id is None
    assert all(n.via_id is not None for n in spec.nodes[1:])
    slot_ids = {s.slot_id for s in spec.slots}
    assert {"shock:priced_in", "shock:analogues", "player:peer_buyers:policy"} <= slot_ids
    assert ("shock:magnitude" in slot_ids) == (
        spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT
    )
    rebuilt = make_spec(spec.shock, run_id="run_other")
    assert rebuilt.input_hash == spec.input_hash


def test_build_spec_timing() -> None:
    spec = make_spec()
    by_id = {n.entity.entity_id: n for n in spec.nodes}
    assert (by_id["tsmc"].lag_class, by_id["tsmc"].onset_hours) == ("immediate", 0.05)
    assert (by_id["skhynix"].lag_class, by_id["skhynix"].onset_hours) == ("next_session", 2.5)
    assert (by_id["amd"].lag_class, by_id["amd"].onset_hours) == ("drift", 17.0)
    assert (by_id["samsung"].lag_class, by_id["samsung"].onset_hours) == ("drift", 26.5)
    assert by_id["asml"].via_id == "tsmc"


def _kb_with(role_ids: set[str], options_ids: set[str]) -> InMemoryKB:
    data = load_mini_kb()
    entities = [
        e.model_copy(update={"role_class": RoleClass.DEVICE_MAKER})
        if e.entity_id in role_ids
        else e
        for e in data.entities
    ]
    states = [
        s.model_copy(update={"iv_source": IvSource.OPTIONS}) if s.entity_id in options_ids else s
        for s in data.market_states
    ]
    return InMemoryKB(data.model_copy(update={"entities": entities, "market_states": states}))


def test_player_members_and_names() -> None:
    kb = _kb_with({"msft", "meta"}, {"nvda"})
    snapshot = make_snapshot(make_spec(kb=kb))
    assert snapshot.players[0].player.name == "Big customers"
    assert snapshot.nodes[0].baseline.label == "Options range"
    kb = InMemoryKB()
    edge = kb.edges_between(["msft", "nvda"])[0]
    closed = {"valid_to": date(2026, 6, 1), "recorded_at": datetime(2026, 12, 2, tzinfo=UTC)}
    kb.upsert_edge(edge.model_copy(update=closed))
    assert make_spec(kb=kb).players[0].member_ids == ["meta"]
    lone = make_spec(make_shock(target_id="tsmc"), kb=kb)
    assert lone.players == []
    assert "player:peer_buyers:policy" not in {s.slot_id for s in lone.slots}
    assert ENGINE.simulate(lone, Stage.FINAL, 1, 2000).scenarios == []


def test_nodes_without_a_link_stay_flat() -> None:
    spec = make_spec()
    snapshot = ENGINE.simulate(spec.model_copy(update={"edges": []}), Stage.FINAL, 1, 2000)
    assert all(n.effect.p50[-1] == 0.0 for n in snapshot.nodes if n.hop > 0)
    assert snapshot.nodes[0].effect.p50[-1] != 0.0


def test_policy_slot_without_table_is_rejected() -> None:
    spec = make_spec()
    slots = [
        s.model_copy(update={"policy": None}) if s.kind == SlotKind.PLAYER_POLICY else s
        for s in spec.slots
    ]
    with pytest.raises(ValidationFailed):
        ENGINE.simulate(spec.model_copy(update={"slots": slots}), Stage.FINAL, 1, 2000)


def test_few_analogues_flag() -> None:
    spec = make_spec()
    assert ENGINE.simulate(spec, Stage.FINAL, 1, 2000).meta.flags == []
    sparse = spec.model_copy(update={"events": spec.events[:2]})
    assert ENGINE.simulate(sparse, Stage.FINAL, 1, 2000).meta.flags == ["few_analogues"]


@pytest.mark.parametrize(
    ("dist", "mean"),
    [
        (Dist(kind=DistKind.POINT, params={"value": 0.3}), 0.3),
        (Dist(kind=DistKind.BETA, params={"mean": 0.2, "n_eff": 5.0}), 0.2),
        (Dist(kind=DistKind.BERNOULLI, params={"p": 0.9}), 0.9),
        (Dist(kind=DistKind.NORMAL, params={"mu": 0.8, "sigma": 0.5}), 0.8),
        (Dist(kind=DistKind.STUDENT_T, params={"mu": -1.0, "sigma": 1.0, "df": 3.0}), -1.0),
        (Dist(kind=DistKind.LOGNORMAL, params={"median": 1.5, "sigma": 0.0}), 1.5),
    ],
)
def test_dist_mean(dist: Dist, mean: float) -> None:
    assert dist_mean(dist) == pytest.approx(mean)
