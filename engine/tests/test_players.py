import numpy as np

from ripple_contracts.enums import RoleClass, SeverityBucket, ShockClass
from ripple_contracts.models import PolicyRow
from ripple_contracts.testing import InMemoryKB, make_shock
from ripple_engine.players import (
    actions,
    base_rate_policy,
    build_player,
    members,
    player_policy_slot,
    policy_matrix,
)


def test_key_person_members_buy_from_the_hub() -> None:
    kb = InMemoryKB()
    entities = kb.list_entities()
    edges = kb.edges_between([e.entity_id for e in entities])
    shock = make_shock(ShockClass.KEY_PERSON_DEPARTURE)
    assert sorted(e.entity_id for e in members(shock, entities, edges)) == ["meta", "msft"]
    player = build_player(shock, entities, edges)
    assert player is not None
    assert player.name == "Cloud buyers"
    assert player.who == "Meta, Microsoft"
    assert player.sees == "Risk to what they buy from Nvidia."
    assert [a.action_id for a in player.actions] == ["hold", "trim", "counter"]
    assert player.decision_t_hours == 48.0


def test_device_makers_only_are_big_customers() -> None:
    kb = InMemoryKB()
    entities = [
        e.model_copy(update={"role_class": RoleClass.DEVICE_MAKER})
        if e.entity_id in {"meta", "msft"}
        else e
        for e in kb.list_entities()
    ]
    edges = kb.edges_between([e.entity_id for e in entities])
    player = build_player(make_shock(), entities, edges)
    assert player is not None
    assert player.name == "Big customers"


def test_spend_cut_members_are_other_cloud_buyers() -> None:
    kb = InMemoryKB()
    shock = make_shock(ShockClass.CUSTOMER_SPEND_CUT)
    player = build_player(shock, kb.list_entities(), [])
    assert player is not None
    assert player.member_ids == ["meta"]
    assert player.name == "Other cloud buyers"
    assert actions(ShockClass.CUSTOMER_SPEND_CUT)[2].label == "Step in"
    assert build_player(shock, [kb.get_entity("msft")], []) is None


def test_base_rates_and_policy_slot() -> None:
    table = base_rate_policy(0.5)
    assert np.allclose(
        policy_matrix(table), [[0.85, 0.10, 0.05], [0.70, 0.20, 0.10], [0.50, 0.30, 0.20]]
    )
    player = build_player(
        make_shock(), InMemoryKB().list_entities(), InMemoryKB().edges_between(["nvda", "msft"])
    )
    assert player is not None
    slot = player_policy_slot(player, 0.5)
    assert slot.slot_id == "player:peer_buyers:policy"
    assert slot.label == "How cloud buyers respond"


def test_policy_matrix_reorders_renormalises_and_fills() -> None:
    rows = [
        PolicyRow(
            bucket=SeverityBucket.SEVERE, probs=[0.0, 0.0, 0.0], rationale="r", precedent="p"
        ),
        PolicyRow(
            bucket=SeverityBucket.MILD,
            probs=[2.0 / 4, 1.0 / 4, 1.0 / 4],
            rationale="r",
            precedent="p",
        ),
        PolicyRow(bucket=SeverityBucket.MILD, probs=[0.1, 0.1, 0.1], rationale="r", precedent="p"),
    ]
    table = base_rate_policy(0.5).model_copy(
        update={"rows": rows, "action_ids": ["counter", "trim", "hold"]}
    )
    matrix = policy_matrix(table)
    assert np.allclose(matrix[0], [0.25, 0.25, 0.5])
    assert np.allclose(matrix[1], [0.70, 0.20, 0.10])
    assert np.allclose(matrix[2], [1.0, 0.0, 0.0])
