import numpy as np
import pytest

from ripple_contracts.models import ScenarioSpec
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.drivers import node_terms
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.run import run


def test_terms_add_up_to_the_mean_pass(any_spec: ScenarioSpec) -> None:
    model = compile_model(any_spec, LEGACY)
    final = final_effect(model, run(model, mean_draws(model)))[0]
    terms = node_terms(model)
    for i, node_terms_i in enumerate(terms):
        assert sum(t.value for t in node_terms_i) == pytest.approx(float(final[i]), abs=1e-9)


def test_terms_name_their_channel(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    terms = node_terms(model)
    assert [t.source for t in terms[model.layout.hub]] == ["analogues", "player"]
    tsmc = terms[model.layout.index("tsmc")]
    assert tsmc[0].source == "theme"
    links = {(str(t.edge), t.via_id) for t in tsmc if t.source == "link"}
    assert ("nvda>tsmc:supplier", "tsmc") in links
    asml = terms[model.layout.index("asml")]
    assert any(t.via_id == "tsmc" and t.value != 0.0 for t in asml if t.source == "link")


def test_no_player_no_secondary_term(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec.model_copy(update={"players": []}), LEGACY)
    assert all(t.source != "player" for row in node_terms(model) for t in row)
    assert np.isfinite([t.value for row in node_terms(model) for t in row]).all()
