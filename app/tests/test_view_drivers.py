import pytest

from ripple_app.view.drivers import (
    THEME_LABEL,
    Term,
    confidence_level,
    node_drivers,
    summarise,
    term,
)
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE, PRICED_IN
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.simulate.drivers import node_terms


def test_tsmc_drivers_name_its_exposure(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    found = node_drivers(key_spec, "tsmc", node_terms(model)[model.layout.index("tsmc")])
    slots = [str(d.slot_id) for d in found.drivers]
    assert "edge:nvda>tsmc:supplier:exposure" in slots
    assert any(d.label == THEME_LABEL and d.slot_id is None for d in found.drivers)
    assert len(found.drivers) <= 4
    assert sum(d.share for d in found.drivers) <= 1.0 + 1e-6
    exposure = next(
        d for d in found.drivers if str(d.slot_id) == "edge:nvda>tsmc:supplier:exposure"
    )
    assert exposure.evidence_ids == ["clm_f1eb577fb7c4eaf6"]


def test_indirect_terms_say_through_whom(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    found = node_terms(model)[model.layout.index("asml")]
    labels = [term(key_spec, "asml", c).label for c in found if c.value != 0.0]
    assert "Through TSMC: share of TSMC sales from Nvidia" in labels


def test_summarise_weights_confidence_and_handles_zero() -> None:
    terms = [
        Term(None, "a", -3.0, 0.6, ()),
        Term(PRICED_IN, "b", 1.0, 1.0, ("e",)),
        Term(MAGNITUDE, "c", 0.0, 0.1, ()),
    ]
    found = summarise(terms, 0.2)
    assert [d.share for d in found.drivers] == [0.75, 0.25]
    assert found.confidence == pytest.approx(0.75 * 0.6 + 0.25 * 1.0)
    empty = summarise([Term(None, "a", 0.0, 0.6, ())], 0.2)
    assert empty.drivers == []
    assert empty.confidence == 0.2


def test_confidence_levels() -> None:
    assert [confidence_level(c) for c in (0.2, 0.45, 0.74, 0.75)] == [1, 2, 2, 3]


def test_no_player_no_player_label(key_spec: ScenarioSpec) -> None:
    spec = key_spec.model_copy(update={"players": []})
    model = compile_model(spec, LEGACY)
    for i, row in enumerate(node_terms(model)):
        entity_id = model.layout.node_ids[i]
        assert all("respond" not in term(spec, entity_id, c).label for c in row)
