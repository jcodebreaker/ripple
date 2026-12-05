import numpy as np

from ripple_app.view.players import histogram, scenario_label, scenarios
from ripple_contracts.models import ScenarioSpec
from ripple_engine.simulate.outcomes import player_outcome


def test_histogram_and_scenarios(key_spec: ScenarioSpec) -> None:
    player = key_spec.players[0]
    action = np.array([0, 0, 0, 1])
    final = np.array([[-1.0, 0.0], [-3.0, 1.0], [-2.0, 2.0], [-9.0, 5.0]])
    outcome = player_outcome(player, action, final, ("nvda", "tsmc"))
    assert [s.share for s in histogram(player, outcome)] == [0.75, 0.25, 0.0]
    groups = scenarios(player, outcome, "nvda")
    assert [g.scenario_id for g in groups] == ["hold", "trim"]
    assert groups[0].hub_p50_final == -2.0
    assert groups[0].node_p50_final == {"nvda": -2.0, "tsmc": 1.0}
    assert groups[1].probability == 0.25
    assert scenario_label(player, "trim") == "Cloud buyers: slow some orders"
