import numpy as np
import pytest

from ripple_contracts.models import ScenarioSpec
from ripple_engine.drivers import THEME_LABEL, Term, confidence_level, node_terms, summarise
from ripple_engine.model import compile_model
from ripple_engine.paths import final_effect
from ripple_engine.sampling import mean_draws
from ripple_engine.simulation import run


def test_terms_add_up_to_the_mean_pass(any_spec: ScenarioSpec) -> None:
    model = compile_model(any_spec)
    final = final_effect(model, run(model, mean_draws(model)))[0]
    terms = node_terms(model)
    for i, node_terms_i in enumerate(terms):
        assert sum(t.value for t in node_terms_i) == pytest.approx(float(final[i]), abs=1e-9)


def test_tsmc_drivers_name_its_exposure(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    terms = node_terms(model)[model.layout.index("tsmc")]
    found = summarise(terms, 0.2)
    slots = [d.slot_id for d in found.drivers]
    assert "edge:nvda>tsmc:supplier:exposure" in slots
    assert any(d.label == THEME_LABEL and d.slot_id is None for d in found.drivers)
    assert len(found.drivers) <= 4
    assert sum(d.share for d in found.drivers) <= 1.0 + 1e-6
    exposure = next(d for d in found.drivers if d.slot_id == "edge:nvda>tsmc:supplier:exposure")
    assert exposure.evidence_ids == ["clm_f1eb577fb7c4eaf6"]


def test_indirect_terms_say_through_whom(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec)
    labels = [t.label for t in node_terms(model)[model.layout.index("asml")] if t.value != 0.0]
    assert "Through TSMC: share of TSMC sales from Nvidia" in labels


def test_summarise_weights_confidence_and_handles_zero() -> None:
    terms = [
        Term(None, "a", -3.0, 0.6, ()),
        Term("s", "b", 1.0, 1.0, ("e",)),
        Term("z", "c", 0.0, 0.1, ()),
    ]
    found = summarise(terms, 0.2)
    assert [d.share for d in found.drivers] == [0.75, 0.25]
    assert found.confidence == pytest.approx(0.75 * 0.6 + 0.25 * 1.0)
    empty = summarise([Term(None, "a", 0.0, 0.6, ())], 0.2)
    assert empty.drivers == []
    assert empty.confidence == 0.2


def test_confidence_levels() -> None:
    assert [confidence_level(c) for c in (0.2, 0.45, 0.74, 0.75)] == [1, 2, 2, 3]


def test_no_player_no_secondary_term(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec.model_copy(update={"players": []}))
    assert all("respond" not in t.label for row in node_terms(model) for t in row)
    assert np.isfinite([t.value for row in node_terms(model) for t in row]).all()
