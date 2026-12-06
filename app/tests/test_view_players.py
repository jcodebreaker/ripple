from ripple_app.view.players import histogram, scenario_label, scenarios
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.results import ActionGroup, PlayerOutcome


def test_histogram_and_scenarios(key_spec: ScenarioSpec) -> None:
    player = key_spec.players[0]
    outcome = PlayerOutcome(
        player_id=player.player_id,
        shares=(("hold", 0.75), ("trim", 0.25), ("counter", 0.0)),
        groups=[
            ActionGroup(
                action_id="hold", probability=0.75, node_p50_final=(("nvda", -2.0), ("tsmc", 1.0))
            ),
            ActionGroup(
                action_id="trim", probability=0.25, node_p50_final=(("nvda", -9.0), ("tsmc", 5.0))
            ),
        ],
    )
    assert [s.share for s in histogram(player, outcome)] == [0.75, 0.25, 0.0]
    groups = scenarios(player, outcome, "nvda")
    assert [g.scenario_id for g in groups] == ["hold", "trim"]
    assert groups[0].hub_p50_final == -2.0
    assert groups[0].node_p50_final == {"nvda": -2.0, "tsmc": 1.0}
    assert groups[1].probability == 0.25
    assert scenario_label(player, "trim") == "Cloud buyers: slow some orders"
