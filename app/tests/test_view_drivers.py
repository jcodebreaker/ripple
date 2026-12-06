import pytest

from ripple_app.view.drivers import (
    THEME_LABEL,
    Term,
    node_drivers,
    summarise,
    term,
)
from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE, PRICED_IN
from ripple_contracts.results import Contribution
from ripple_engine import create_engine


def contributions(spec: ScenarioSpec, entity_id: str) -> list[Contribution]:
    result = create_engine().simulate(spec, Stage.FINAL, 200)
    return next(n.contributions for n in result.nodes if n.entity_id == entity_id)


def test_tsmc_drivers_name_its_exposure(key_spec: ScenarioSpec) -> None:
    found = node_drivers(key_spec, "tsmc", contributions(key_spec, "tsmc"))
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
    found = contributions(key_spec, "asml")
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
