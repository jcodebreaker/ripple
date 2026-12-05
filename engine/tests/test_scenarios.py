import numpy as np

from ripple_engine.simulate.outcomes import groups, shares


def test_shares_and_groups() -> None:
    action = np.array([0, 0, 0, 1])
    final = np.array([[-1.0, 0.0], [-3.0, 1.0], [-2.0, 2.0], [-9.0, 5.0]])
    assert shares(action) == (("hold", 0.75), ("trim", 0.25), ("counter", 0.0))
    found = groups(action, final, ("nvda", "tsmc"))
    assert [g.action_id for g in found] == ["hold", "trim"]
    assert found[0].node_p50_final == (("nvda", -2.0), ("tsmc", 1.0))
    assert found[1].probability == 0.25
