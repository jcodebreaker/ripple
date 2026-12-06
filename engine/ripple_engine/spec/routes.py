import math
from dataclasses import dataclass

from ripple_contracts.enums import Calendar, ExposureBasis, LagClass
from ripple_contracts.judgement import NOT_IMMEDIATE
from ripple_contracts.models import Edge, Entity

MAX_HOPS = 2
FAST_ONSET = {Calendar.US: 0.05, Calendar.JP: 2.5, Calendar.KR: 2.5, Calendar.TW: 3.5}
DRIFT_ONSET = {Calendar.US: 17.0, Calendar.JP: 26.5, Calendar.KR: 26.5, Calendar.TW: 27.5}


@dataclass(frozen=True)
class Route:
    hop: int
    score: float
    via: Edge | None


def link_score(edge: Edge) -> float:
    return edge.p_exists * math.sqrt(edge.exposure_mean)


def _next_hop(
    routes: dict[str, Route], frontier: set[str], edges: list[Edge], hop: int
) -> dict[str, Route]:
    reached: dict[str, Route] = {}
    for edge in edges:
        if edge.src_id not in frontier or edge.dst_id in routes:
            continue
        score = routes[edge.src_id].score * link_score(edge)
        best = reached.get(edge.dst_id)
        if best is None or score > best.score:
            reached[edge.dst_id] = Route(hop=hop, score=score, via=edge)
    return reached


def find_routes(hub_id: str, edges: list[Edge], allowed: set[str]) -> dict[str, Route]:
    usable = sorted(
        (e for e in edges if e.src_id in allowed and e.dst_id in allowed and e.src_id != e.dst_id),
        key=lambda e: e.edge_id,
    )
    routes = {hub_id: Route(hop=0, score=1.0, via=None)}
    frontier = {hub_id}
    for hop in range(1, MAX_HOPS + 1):
        reached = _next_hop(routes, frontier, usable, hop)
        routes.update(reached)
        frontier = set(reached)
    return routes


def timing(entity: Entity, route: Route) -> tuple[LagClass, float]:
    if route.via is None:
        return LagClass.IMMEDIATE, 0.0
    if route.hop == 1 and route.via.exposure_basis != ExposureBasis.CLASS_PRIOR:
        fast = LagClass.IMMEDIATE if entity.calendar == Calendar.US else LagClass.NEXT_SESSION
        return fast, FAST_ONSET[entity.calendar]
    return LagClass.DRIFT, DRIFT_ONSET[entity.calendar]


def judged_timing(entity: Entity, lag: LagClass) -> tuple[LagClass, float]:
    calendar = entity.calendar
    if lag is LagClass.IMMEDIATE and calendar in NOT_IMMEDIATE:
        lag = LagClass.NEXT_SESSION
    if lag is LagClass.DRIFT or (lag is LagClass.NEXT_SESSION and calendar not in NOT_IMMEDIATE):
        return lag, DRIFT_ONSET[calendar]
    return lag, FAST_ONSET[calendar]
