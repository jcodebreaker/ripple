import pytest

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Beta,
    BetaParams,
    Normal,
    Point,
    PointParams,
)
from ripple_contracts.enums import DistKind, ParamSource, ShockClass, SlotKind, SlotStatus
from ripple_contracts.errors import NotFoundError
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import MarketState, ScenarioSpec
from ripple_contracts.refs import ANALOGUES, MAGNITUDE, PRICED_IN, PolicySlot
from ripple_engine.params.registry import LEGACY
from ripple_engine.spec.build import build_spec, market_states
from ripple_testing import InMemoryKB, make_shock
from ripple_testing.mini_kb import load_mini_kb

RUN_ID = "run_000000000002"


def nodes_by_id(spec: ScenarioSpec) -> dict[str, tuple[int, str | None, str, float]]:
    return {
        n.entity.entity_id: (n.hop, n.via_id, n.lag_class.value, n.onset_hours) for n in spec.nodes
    }


def test_key_person_nodes_and_timing() -> None:
    spec = build_spec(make_shock(ShockClass.KEY_PERSON_DEPARTURE), InMemoryKB(), RUN_ID, LEGACY)
    nodes = nodes_by_id(spec)
    assert nodes["nvda"] == (0, None, "immediate", 0.0)
    assert nodes["tsmc"] == (1, "nvda", "immediate", 0.05)
    assert nodes["skhynix"] == (1, "nvda", "next_session", 2.5)
    assert nodes["amd"] == (1, "nvda", "drift", 17.0)
    assert nodes["asml"] == (2, "tsmc", "drift", 17.0)
    assert nodes["samsung"] == (2, "skhynix", "drift", 26.5)
    assert [n.hop for n in spec.nodes] == sorted(n.hop for n in spec.nodes)


def test_slots_follow_the_edges() -> None:
    spec = build_spec(make_shock(ShockClass.KEY_PERSON_DEPARTURE), InMemoryKB(), RUN_ID, LEGACY)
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


def test_spend_cut_spec_has_magnitude_and_other_buyers() -> None:
    spec = build_spec(make_shock(ShockClass.CUSTOMER_SPEND_CUT), InMemoryKB(), RUN_ID, LEGACY)
    slots = {s.slot_id: s for s in spec.slots}
    magnitude = slots[str(MAGNITUDE)].dist
    assert magnitude is not None
    assert magnitude == Point(kind=DistKind.POINT, params=PointParams(value=0.2))
    assert slots[str(MAGNITUDE)].confidence == 1.0
    assert spec.players[0].member_ids == ["meta"]
    assert spec.players[0].name == "Other cloud buyers"


def test_missing_magnitude_falls_back_to_reference_cut() -> None:
    shock = make_shock(ShockClass.CUSTOMER_SPEND_CUT).model_copy(update={"magnitude": None})
    slot = next(
        s
        for s in build_spec(shock, InMemoryKB(), RUN_ID, LEGACY).slots
        if s.slot_id == str(MAGNITUDE)
    )
    assert slot.dist is not None
    assert slot.dist == Point(kind=DistKind.POINT, params=PointParams(value=0.2))
    assert slot.confidence == 0.3


def test_params_overlay_and_theme_vol() -> None:
    spec = build_spec(make_shock(), InMemoryKB(), RUN_ID, LEGACY)
    params = {p.name: p for p in spec.params}
    assert params["kappa_supplier"].source == ParamSource.FITTED
    kappa = params["kappa_supplier"].dist
    assert isinstance(kappa, Normal)
    assert kappa.params.mu == pytest.approx((0.7 / 0.09 + 0.8 / 0.25) / (1 / 0.09 + 1 / 0.25))
    assert params["theme_vol_daily"].dist == Point(
        kind=DistKind.POINT, params=PointParams(value=0.019)
    )
    assert params["exposure_alpha"].source == ParamSource.PRIOR
    assert [p.name for p in spec.params] == sorted(params)


def test_hash_spec_id_and_determinism() -> None:
    first = build_spec(make_shock(), InMemoryKB(), RUN_ID, LEGACY)
    second = build_spec(make_shock(), InMemoryKB(), "run_000000000003", LEGACY)
    assert first.input_hash == spec_input_hash(first)
    assert first.input_hash == second.input_hash
    assert first.spec_id == f"{RUN_ID}:s1"
    assert first.created_at.date() == first.shock.as_of
    assert len(first.grid) == 32


def test_nodes_without_market_state_are_dropped() -> None:
    data = load_mini_kb()
    data = data.model_copy(
        update={"market_states": [s for s in data.market_states if s.entity_id != "tsmc"]}
    )
    kb = InMemoryKB(data)
    spec = build_spec(make_shock(), kb, RUN_ID, LEGACY)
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
        build_spec(make_shock(), kb, RUN_ID, LEGACY)


def test_market_states_happy_path() -> None:
    states: dict[str, MarketState] = market_states(InMemoryKB(), ["nvda", "tsmc"])
    assert sorted(states) == ["nvda", "tsmc"]


def test_committed_fixtures_match_the_builder(
    any_spec: ScenarioSpec,
) -> None:
    rebuilt = build_spec(
        make_shock(any_spec.shock.shock_class), InMemoryKB(), any_spec.run_id, LEGACY
    )
    assert rebuilt == any_spec


def test_player_needs_members() -> None:
    data = load_mini_kb()
    kb = InMemoryKB(
        data.model_copy(update={"edges": [e for e in data.edges if e.dst_id != "nvda"]})
    )
    spec = build_spec(make_shock(), kb, RUN_ID, LEGACY)
    assert spec.players == []
    assert all(s.kind != SlotKind.PLAYER_POLICY for s in spec.slots)
