import pytest

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Beta,
    BetaParams,
    Point,
    PointParams,
)
from ripple_contracts.enums import DistKind, ShockClass, SlotKind, SlotStatus
from ripple_contracts.errors import NotFoundError
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import ANALOGUES, MAGNITUDE, PRICED_IN, PolicySlot
from ripple_engine.params.registry import SHIPPED_REGISTRY
from ripple_engine.spec.build import build_spec
from ripple_testing import InMemoryKB, make_shock
from ripple_testing.mini_kb import load_mini_kb

RUN_ID = "run_000000000002"


def nodes_by_id(spec: ScenarioSpec) -> dict[str, tuple[int, str | None, str, float]]:
    return {
        n.entity.entity_id: (n.hop, n.via_id, n.lag_class.value, n.onset_hours) for n in spec.nodes
    }


def test_built_specs_carry_timing_players_and_a_stable_hash() -> None:
    spec = build_spec(
        make_shock(ShockClass.KEY_PERSON_DEPARTURE), InMemoryKB(), RUN_ID, SHIPPED_REGISTRY
    )
    nodes = nodes_by_id(spec)
    assert nodes["nvda"] == (0, None, "immediate", 0.0)
    assert nodes["tsmc"] == (1, "nvda", "immediate", 0.05)
    assert nodes["skhynix"] == (1, "nvda", "next_session", 2.5)
    assert nodes["amd"] == (1, "nvda", "drift", 17.0)
    assert nodes["asml"] == (2, "tsmc", "drift", 17.0)
    assert nodes["samsung"] == (2, "skhynix", "drift", 26.5)
    assert [n.hop for n in spec.nodes] == sorted(n.hop for n in spec.nodes)
    other_run = build_spec(make_shock(), InMemoryKB(), "run_000000000003", SHIPPED_REGISTRY)
    assert spec.input_hash == spec_input_hash(spec) == other_run.input_hash
    assert spec.spec_id == f"{RUN_ID}:s1"
    assert spec.created_at.date() == spec.shock.as_of
    cut = build_spec(
        make_shock(ShockClass.CUSTOMER_SPEND_CUT), InMemoryKB(), RUN_ID, SHIPPED_REGISTRY
    )
    magnitude = next(s for s in cut.slots if s.slot_id == str(MAGNITUDE))
    assert magnitude.dist == Point(kind=DistKind.POINT, params=PointParams(value=0.2))
    assert magnitude.confidence == 1.0
    assert cut.players[0].member_ids == ["meta"]


def test_slots_follow_the_edges() -> None:
    spec = build_spec(
        make_shock(ShockClass.KEY_PERSON_DEPARTURE), InMemoryKB(), RUN_ID, SHIPPED_REGISTRY
    )
    slots = {s.slot_id: s for s in spec.slots}
    for edge in spec.edges:
        exposure = slots[f"edge:{edge.edge_id}:exposure"]
        assert exposure.dist is not None
        assert exposure.dist == Beta(
            kind=DistKind.BETA,
            params=BetaParams(mean=edge.exposure_mean, n_eff=edge.exposure_n_eff),
        )
        assert exposure.evidence_ids == edge.evidence_ids
        assert exposure.confidence == edge.confidence
        exists = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.p_exists))
        assert slots[f"edge:{edge.edge_id}:exists"].dist == exists
        assert (f"edge:{edge.edge_id}:sign" in slots) == (edge.type == "rival")
    assert all(s.status == SlotStatus.KB for s in spec.slots)
    priced_in = slots[str(PRICED_IN)].dist
    assert priced_in is not None
    assert priced_in == Beta(kind=DistKind.BETA, params=BetaParams(mean=0.05, n_eff=10.0))
    assert slots[str(PRICED_IN)].confidence == 0.3
    assert str(MAGNITUDE) not in slots
    analogues = slots[str(ANALOGUES)]
    assert analogues.analogues is not None
    assert len(analogues.analogues.event_ids) == 6
    assert analogues.confidence == pytest.approx(6 / 30)
    policy = slots[str(PolicySlot("peer_buyers"))]
    assert policy.policy is not None
    assert policy.policy.source == "base_rate"
    assert policy.confidence == 0.3


def test_missing_magnitude_falls_back_to_reference_cut() -> None:
    shock = make_shock(ShockClass.CUSTOMER_SPEND_CUT).model_copy(update={"magnitude": None})
    slot = next(
        s
        for s in build_spec(shock, InMemoryKB(), RUN_ID, SHIPPED_REGISTRY).slots
        if s.slot_id == str(MAGNITUDE)
    )
    assert slot.dist is not None
    assert slot.dist == Point(kind=DistKind.POINT, params=PointParams(value=0.2))
    assert slot.confidence == 0.3


def test_nodes_without_market_state_are_dropped() -> None:
    data = load_mini_kb()
    data = data.model_copy(
        update={"market_states": [s for s in data.market_states if s.entity_id != "tsmc"]}
    )
    kb = InMemoryKB(data)
    spec = build_spec(make_shock(), kb, RUN_ID, SHIPPED_REGISTRY)
    ids = {n.entity.entity_id for n in spec.nodes}
    assert "tsmc" not in ids
    assert "asml" not in ids
    assert all("tsmc" not in (e.src_id, e.dst_id) for e in spec.edges)


def test_missing_hub_state_is_an_error() -> None:
    data = load_mini_kb()
    kb = InMemoryKB(
        data.model_copy(
            update={"market_states": [s for s in data.market_states if s.entity_id != "nvda"]}
        )
    )
    with pytest.raises(NotFoundError):
        build_spec(make_shock(), kb, RUN_ID, SHIPPED_REGISTRY)


def test_the_builder_matches_the_committed_fixtures_and_leaves_wording_blank(
    any_spec: ScenarioSpec,
) -> None:
    rebuilt = build_spec(
        make_shock(ShockClass(any_spec.shock.shock_class)),
        InMemoryKB(),
        any_spec.run_id,
        SHIPPED_REGISTRY,
    )
    assert rebuilt.input_hash == any_spec.input_hash
    assert [s.slot_id for s in rebuilt.slots] == [s.slot_id for s in any_spec.slots]
    assert not [s.slot_id for s in rebuilt.slots if s.label]
    texts = [(p.name, p.who, p.sees) for p in rebuilt.players]
    texts += [(a.label, a.description, "") for p in rebuilt.players for a in p.actions]
    assert set(texts) == {("", "", "")}


def test_player_needs_members() -> None:
    data = load_mini_kb()
    kb = InMemoryKB(
        data.model_copy(update={"edges": [e for e in data.edges if e.dst_id != "nvda"]})
    )
    spec = build_spec(make_shock(), kb, RUN_ID, SHIPPED_REGISTRY)
    assert spec.players == []
    assert all(s.kind != SlotKind.PLAYER_POLICY for s in spec.slots)
