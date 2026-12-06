from collections import Counter
from collections.abc import Mapping, Sequence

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


def check_day(day: DayObs, edges: Sequence[Edge]) -> None:
    loops = [e.edge_id for e in edges if e.src_id == e.dst_id]
    repeated = [k for k, n in Counter(e.edge_id for e in edges).items() if n > 1]
    hub = day.hub_day.hub
    if loops or repeated or hub in day.names:
        raise DataError(
            f"{hub} on {day.hub_day.day}: self-links {loops}, repeated links {repeated}, "
            f"hub scored {hub in day.names}"
        )


def hub_scenario(day: DayObs, ids: Sequence[str], edges: Sequence[Edge], arm: Arm) -> HubScenario:
    kinds = {k.id for k in arm.registry.link_kinds}
    kept = tuple(e for e in edges if e.type in kinds)
    return HubScenario(
        node_ids=tuple(ids),
        hub=day.hub_day.hub,
        edges=supplier_share_links(kept) if arm == SUPPLIER_SHARE else kept,
        names=day.names,
        beta_sector=day.beta_theme,
        move=day.hub_day.ar_hub,
    )


def point_set(kappas: Sequence[Kappas], phi: Sequence[float], arm: Arm, options: Options) -> Points:
    columns = {
        kind.kappa: np.array([row.get(EdgeType(kind.id), 0.0) for row in kappas], dtype=np.float64)
        for kind in arm.registry.link_kinds
    }
    return Points(columns, np.array(phi, dtype=np.float64), options.alpha, options.delta)


def table_points(table: ParamTable, hub: str, arm: Arm, options: Options) -> Points:
    return point_set([table.kappa], [table.phi_point(hub)], arm, options)


def arm_values(
    day: DayObs,
    ids: Sequence[str],
    edges: Sequence[Edge],
    scored: tuple[Arm, Points],
    mappings: Sequence[Mapping[str, str]] | None = None,
) -> FloatArray:
    check_day(day, edges)
    arm, values = scored
    compiled = compile_scenario(hub_scenario(day, ids, edges, arm), arm)
    relabel = None if mappings is None else compiled.relabel(mappings)
    found: FloatArray = compiled.evaluate(values, relabel)
    return found


def arm_points(table: ParamTable, hub: str, options: Options) -> dict[str, tuple[Arm, Points]]:
    model = propagation(options)
    return {
        "B1": (SECTOR_BETA, table_points(table, hub, SECTOR_BETA, options)),
        "B2": (SUPPLIER_SHARE, supplier_share_points(options)),
        "M": (model, table_points(table, hub, model, options)),
    }


def predict(
    day: DayObs, ids: Sequence[str], edges: Sequence[Edge], table: ParamTable, options: Options
) -> dict[str, FloatArray]:
    check_day(day, edges)
    found = {
        arm: arm_values(day, ids, edges, scored)[0]
        for arm, scored in arm_points(table, day.hub_day.hub, options).items()
    }
    return {**found, "B1*": day.beta_theme * day.theta_target}
