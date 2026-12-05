from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.arms import (
    SECTOR_BETA,
    SUPPLIER_SHARE,
    propagation,
    supplier_share_links,
    supplier_share_points,
)
from ripple_data.killtest.models import DayObs, FloatArray, Options
from ripple_data.killtest.table import ParamTable
from ripple_engine.backtest import Arm, HubScenario, Points, compile_scenario

type Kappas = Mapping[EdgeType, float]


def _check(day: DayObs, edges: Sequence[Edge]) -> None:
    loops = [e.edge_id for e in edges if e.src_id == e.dst_id]
    repeated = [k for k, n in Counter(e.edge_id for e in edges).items() if n > 1]
    hub = day.hub_day.hub
    if loops or repeated or hub in day.names:
        raise DataError(
            f"{hub} on {day.hub_day.day}: self-links {loops}, repeated links {repeated}, "
            f"hub scored {hub in day.names}"
        )


def hub_scenario(day: DayObs, ids: Sequence[str], edges: Sequence[Edge], arm: Arm) -> HubScenario:
    _check(day, edges)
    kinds = {k.id for k in arm.registry.link_kinds}
    return HubScenario(
        node_ids=tuple(ids),
        hub=day.hub_day.hub,
        edges=tuple(e for e in edges if e.type in kinds),
        names=day.names,
        beta_sector=day.beta_theme,
        move=day.hub_day.ar_hub,
    )


def point_set(kappas: Sequence[Kappas], phi: Sequence[float], arm: Arm, options: Options) -> Points:
    columns = {
        kind.kappa: np.array([row.get(kind.id, 0.0) for row in kappas], dtype=np.float64)
        for kind in arm.registry.link_kinds
    }
    return Points(columns, np.array(phi, dtype=np.float64), options.alpha, options.delta)


def table_points(table: ParamTable, hub: str, arm: Arm, options: Options) -> Points:
    return point_set([table.kappa], [table.phi_point(hub)], arm, options)


def _run(scenario: HubScenario, arm: Arm, points: Points) -> FloatArray:
    row: FloatArray = compile_scenario(scenario, arm).evaluate(points)[0]
    return row


def predict(
    day: DayObs, ids: Sequence[str], edges: Sequence[Edge], table: ParamTable, options: Options
) -> dict[str, FloatArray]:
    hub = day.hub_day.hub
    model = propagation(options)
    direct = hub_scenario(day, ids, edges, SUPPLIER_SHARE)
    direct = replace(direct, edges=supplier_share_links(direct.edges))
    return {
        "B1": _run(
            hub_scenario(day, ids, edges, SECTOR_BETA),
            SECTOR_BETA,
            table_points(table, hub, SECTOR_BETA, options),
        ),
        "B2": _run(direct, SUPPLIER_SHARE, supplier_share_points(options)),
        "M": _run(
            hub_scenario(day, ids, edges, model), model, table_points(table, hub, model, options)
        ),
        "B1*": day.beta_theme * day.theta_target,
    }
