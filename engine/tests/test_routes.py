from ripple_contracts.enums import Calendar, ExposureBasis, LagClass
from ripple_contracts.models import Edge, ScenarioSpec
from ripple_contracts.testing import InMemoryKB
from ripple_engine.routes import Route, find_routes, link_score, timing


def test_routes_pick_the_strongest_path() -> None:
    kb = InMemoryKB()
    edges = kb.edges_between([e.entity_id for e in kb.list_entities()])
    routes = find_routes("nvda", edges, {e.entity_id for e in kb.list_entities()})
    assert routes["nvda"].hop == 0
    assert routes["tsmc"].hop == 1
    assert routes["asml"].via is not None
    assert routes["asml"].via.src_id == "tsmc"
    assert routes["asml"].score == link_score(routes["tsmc"].via or edges[0]) * link_score(
        routes["asml"].via
    )
    assert "msft" in routes
    assert all(r.hop <= 2 for r in routes.values())


def test_routes_respect_allowed_nodes() -> None:
    kb = InMemoryKB()
    edges = kb.edges_between([e.entity_id for e in kb.list_entities()])
    routes = find_routes("nvda", edges, {"nvda", "tsmc"})
    assert set(routes) == {"nvda", "tsmc"}


def _edge(spec: ScenarioSpec, basis: ExposureBasis) -> Edge:
    return spec.edges[0].model_copy(update={"exposure_basis": basis})


def test_timing_table(key_spec: ScenarioSpec) -> None:
    disclosed = _edge(key_spec, ExposureBasis.DISCLOSED)
    prior = _edge(key_spec, ExposureBasis.CLASS_PRIOR)
    entity = key_spec.nodes[1].entity
    cases = [
        (Calendar.US, Route(0, 1.0, None), (LagClass.IMMEDIATE, 0.0)),
        (Calendar.US, Route(1, 1.0, disclosed), (LagClass.IMMEDIATE, 0.05)),
        (Calendar.JP, Route(1, 1.0, disclosed), (LagClass.NEXT_SESSION, 2.5)),
        (Calendar.KR, Route(1, 1.0, disclosed), (LagClass.NEXT_SESSION, 2.5)),
        (Calendar.TW, Route(1, 1.0, disclosed), (LagClass.NEXT_SESSION, 3.5)),
        (Calendar.US, Route(1, 1.0, prior), (LagClass.DRIFT, 17.0)),
        (Calendar.US, Route(2, 1.0, disclosed), (LagClass.DRIFT, 17.0)),
        (Calendar.JP, Route(2, 1.0, disclosed), (LagClass.DRIFT, 26.5)),
        (Calendar.TW, Route(1, 1.0, prior), (LagClass.DRIFT, 27.5)),
    ]
    for calendar, route, expected in cases:
        assert timing(entity.model_copy(update={"calendar": calendar}), route) == expected
