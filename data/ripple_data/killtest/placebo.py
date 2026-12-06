from collections.abc import Sequence

import numpy as np

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_data.killtest.evaluate import loo_fits
from ripple_data.killtest.fitting import loo_kappas
from ripple_data.killtest.graph import Graph, permutations
from ripple_data.killtest.metrics import spearman
from ripple_data.killtest.models import DayObs, Fit, FloatArray, Options, Placebo
from ripple_data.killtest.scenario import arm_points, arm_values, check_day, point_set
from ripple_data.killtest.table import param_table

PLACEBO_DRAWS = 1000
PLACEBO_SEED = 20261204

type Mappings = Sequence[dict[str, str]]


def _kappa_rows(
    days: list[DayObs], graph: Graph, options: Options, frozen_fit: Fit | None, mappings: Mappings
) -> list[list[dict[str, float]]]:
    if frozen_fit is not None:
        return [[frozen_fit.kappa] for _ in days]
    per_draw = [loo_kappas(days, graph.relabelled(m), options.types) for m in mappings]
    return [[draw[position] for draw in per_draw] for position in range(len(days))]


def day_gains(
    day: DayObs,
    ids: Sequence[str],
    edges: Sequence[Edge],
    scored: tuple[Fit, list[dict[str, float]], Options],
    mappings: Mappings,
) -> dict[str, FloatArray]:
    fit, kappas, options = scored
    check_day(day, edges)
    table = param_table(fit)
    points = arm_points(table, day.hub_day.hub, options)
    base = spearman(arm_values(day, ids, edges, points["B1"])[0], day.y)
    model = points["M"][0]
    rows = [{EdgeType(k): v for k, v in kappa.items()} for kappa in kappas]
    phi = [table.phi_point(day.hub_day.hub)] * len(rows)
    points["M"] = (model, point_set(rows, phi, model, options))
    return {
        key: np.array(
            [spearman(r, day.y) - base for r in arm_values(day, ids, edges, points[key], mappings)]
        )
        for key in ("B2", "M")
    }


def run_placebo(
    days: list[DayObs],
    graph: Graph,
    edges: Sequence[Sequence[Edge]],
    options: Options,
    frozen_fit: Fit | None,
    mappings: Mappings,
) -> dict[str, Placebo]:
    if not days or not mappings:
        return {"B2": Placebo(np.empty(0)), "M": Placebo(np.empty(0))}
    fits = loo_fits(days, graph, options) if frozen_fit is None else [frozen_fit] * len(days)
    kappas = _kappa_rows(days, graph, options, frozen_fit, mappings)
    found = [
        day_gains(day, graph.ids, day_edges, (fit, rows, options), mappings)
        for day, day_edges, fit, rows in zip(days, edges, fits, kappas, strict=True)
    ]
    return {
        key: Placebo(
            np.array([float(np.mean(row)) for row in np.vstack([f[key] for f in found]).T.copy()])
        )
        for key in ("B2", "M")
    }


def placebo_mappings(
    ids: list[str], hubs: set[str], draws: int = PLACEBO_DRAWS, seed: int = PLACEBO_SEED
) -> list[dict[str, str]]:
    return permutations(ids, hubs, draws, seed)
