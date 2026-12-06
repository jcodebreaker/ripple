import numpy as np

from ripple_contracts.enums import EdgeType, SeverityBucket, ShockClass
from ripple_contracts.models import PolicyRow
from ripple_contracts.registry import PlayerRule
from ripple_engine.params.players import (
    actions,
    base_rate_policy,
    build_player,
    members,
    policy_matrix,
)
from ripple_engine.params.registry import SHIPPED_REGISTRY
from ripple_engine.params.wording import PlayerWording
from ripple_testing import InMemoryKB, make_shock


def _rule(shock_class: ShockClass) -> PlayerRule:
    rule = SHIPPED_REGISTRY.template(shock_class).player
    assert rule is not None
    return rule


def _wording(shock_class: ShockClass) -> PlayerWording:
    wording = WORDS.templates[shock_class].player
    assert wording is not None
    return wording


WORDS = SHIPPED_REGISTRY.words()
KEY, KEY_WORDS = _rule(ShockClass.KEY_PERSON_DEPARTURE), _wording(ShockClass.KEY_PERSON_DEPARTURE)
CUT, CUT_WORDS = _rule(ShockClass.CUSTOMER_SPEND_CUT), _wording(ShockClass.CUSTOMER_SPEND_CUT)


def test_key_person_members_buy_from_the_hub() -> None:
    kb = InMemoryKB()
    entities = kb.list_entities()
    edges = kb.edges_between([e.entity_id for e in entities])
    shock = make_shock(ShockClass.KEY_PERSON_DEPARTURE)
    assert sorted(e.entity_id for e in members(shock, entities, edges, KEY)) == ["meta", "msft"]
    player = build_player(shock, entities, edges, KEY, KEY_WORDS)
    assert player is not None
    assert player.name == "Cloud buyers"
    assert player.who == "Meta, Microsoft"
    assert player.sees == "Risk to what they buy from Nvidia."
    assert [a.action_id for a in player.actions] == ["hold", "trim", "counter"]
    assert player.decision_t_hours == 48.0
    assert members(shock, entities, [], KEY) == []
    unlinked = KEY.model_copy(update={"into_origin": False})
    assert sorted(e.entity_id for e in members(shock, entities, [], unlinked)) == ["meta", "msft"]
    assert (
        members(shock, entities, edges, KEY.model_copy(update={"buys_through": EdgeType.CUSTOMER}))
        == []
    )


def test_spend_cut_members_are_other_cloud_buyers() -> None:
    kb = InMemoryKB()
    shock = make_shock(ShockClass.CUSTOMER_SPEND_CUT)
    player = build_player(shock, kb.list_entities(), [], CUT, CUT_WORDS)
    assert player is not None
    assert player.member_ids == ["meta"]
    assert player.name == "Other cloud buyers"
    assert actions(CUT_WORDS)[2].label == "Step in"
    assert build_player(shock, [kb.get_entity("msft")], [], CUT, CUT_WORDS) is None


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
    table = base_rate_policy(KEY, WORDS, 0.5).model_copy(
        update={"rows": rows, "action_ids": ["counter", "trim", "hold"]}
    )
    matrix = policy_matrix(table, KEY)
    assert np.allclose(matrix[0], [0.25, 0.25, 0.5])
    assert np.allclose(matrix[1], [0.70, 0.20, 0.10])
    assert np.allclose(matrix[2], [1.0, 0.0, 0.0])
