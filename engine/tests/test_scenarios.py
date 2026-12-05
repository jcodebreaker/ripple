import numpy as np

from ripple_contracts.models import ScenarioSpec
from ripple_engine.scenarios import histogram, scenario_label, scenarios


def test_histogram_and_scenarios(key_spec: ScenarioSpec) -> None:
    player = key_spec.players[0]
    action = np.array([0, 0, 0, 1])
    final = np.array([[-1.0, 0.0], [-3.0, 1.0], [-2.0, 2.0], [-9.0, 5.0]])
    shares = histogram(player, action)
    assert [s.share for s in shares] == [0.75, 0.25, 0.0]
    groups = scenarios(player, action, final, ("nvda", "tsmc"), 0)
    assert [g.scenario_id for g in groups] == ["hold", "trim"]
    assert groups[0].hub_p50_final == -2.0
    assert groups[0].node_p50_final == {"nvda": -2.0, "tsmc": 1.0}
    assert groups[1].probability == 0.25
    assert scenario_label(player, "trim") == "Cloud buyers: slow some orders"
