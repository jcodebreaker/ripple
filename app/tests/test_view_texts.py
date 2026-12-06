from ripple_app.view.texts import node_why
from ripple_contracts.enums import ExposureBasis, ShockClass
from ripple_contracts.models import ScenarioSpec


def test_why_variants(key_spec: ScenarioSpec, cut_spec: ScenarioSpec) -> None:
    names = {n.entity.entity_id: n.entity.short_name for n in key_spec.nodes}
    hub = key_spec.nodes[0]
    assert "starts here" in node_why(hub, None, names, ShockClass.KEY_PERSON_DEPARTURE, -1.0).text
    tsmc = next(n for n in key_spec.nodes if n.entity.entity_id == "tsmc")
    edge = next(e for e in key_spec.edges if e.edge_id == "nvda>tsmc:supplier")
    why = node_why(tsmc, edge, names, ShockClass.KEY_PERSON_DEPARTURE, -1.0)
    assert why.refs == ["s:edge:nvda>tsmc:supplier:exposure"]
    assert why.text.endswith("falls.")
    cut = node_why(tsmc, edge, names, ShockClass.CUSTOMER_SPEND_CUT, -1.0)
    assert cut.refs == ["s:edge:nvda>tsmc:supplier:exposure", "s:shock:magnitude"]
    prior = edge.model_copy(update={"exposure_basis": ExposureBasis.CLASS_PRIOR})
    assert node_why(tsmc, prior, names, ShockClass.KEY_PERSON_DEPARTURE, 1.0).refs == []
    assert "whole sector" in node_why(tsmc, None, names, ShockClass.KEY_PERSON_DEPARTURE, 0.0).text
    asml = next(n for n in key_spec.nodes if n.entity.entity_id == "asml")
    via = next(e for e in key_spec.edges if e.edge_id == "tsmc>asml:supplier")
    assert (
        "itself exposed" in node_why(asml, via, names, ShockClass.KEY_PERSON_DEPARTURE, -1.0).text
    )
    msft = cut_spec.nodes[0]
    assert (
        "cutting back"
        in node_why(
            msft, None, names | {"msft": "Microsoft"}, ShockClass.CUSTOMER_SPEND_CUT, 0.0
        ).text
    )
