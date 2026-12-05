import numpy as np

from ripple_data.killtest.evaluate import channel, loo_fits
from ripple_data.killtest.fitting import loo_kappas, phi_for
from ripple_data.killtest.graph import Graph, permutations
from ripple_data.killtest.metrics import spearman
from ripple_data.killtest.models import DayObs, Fit, FloatArray, Options, Placebo

PLACEBO_DRAWS = 1000
PLACEBO_SEED = 20261204


def _b1(days: list[DayObs], fits: list[Fit]) -> list[FloatArray]:
    return [
        d.beta_theme * phi_for(f, d.hub_day.hub) * d.hub_day.ar_hub
        for d, f in zip(days, fits, strict=True)
    ]


def _gains(
    days: list[DayObs],
    graphs: list[Graph],
    b1: list[FloatArray],
    kappas: list[dict[str, float]],
    options: Options,
) -> tuple[float, float]:
    b2_gain = []
    m_gain = []
    for day, graph, base, kappa in zip(days, graphs, b1, kappas, strict=True):
        base_rho = spearman(base, day.y)
        b2 = graph.b2(day.hub_day.hub, day.names) * day.hub_day.ar_hub
        g = channel(day, graph, kappa, options)
        model = base + g if options.theme else g
        b2_gain.append(spearman(b2, day.y) - base_rho)
        m_gain.append(spearman(model, day.y) - base_rho)
    return float(np.mean(b2_gain)), float(np.mean(m_gain))


def _relabelled(graphs: list[Graph], mapping: dict[str, str]) -> list[Graph]:
    moved: dict[int, Graph] = {}
    for graph in graphs:
        if id(graph) not in moved:
            moved[id(graph)] = graph.relabelled(mapping)
    return [moved[id(g)] for g in graphs]


def run_placebo(
    days: list[DayObs],
    graphs: list[Graph],
    options: Options,
    frozen_fit: Fit | None,
    mappings: list[dict[str, str]],
) -> dict[str, Placebo]:
    if not days:
        return {"B2": Placebo(np.empty(0)), "M": Placebo(np.empty(0))}
    per_day = graphs if len(graphs) == len(days) else [graphs[0]] * len(days)
    fits = loo_fits(days, per_day[0], options) if frozen_fit is None else [frozen_fit] * len(days)
    b1 = _b1(days, fits)
    b2_gains = np.empty(len(mappings), dtype=np.float64)
    m_gains = np.empty(len(mappings), dtype=np.float64)
    for draw, mapping in enumerate(mappings):
        moved = _relabelled(per_day, mapping)
        if frozen_fit is None:
            kappas = loo_kappas(days, moved[0], options.types)
        else:
            kappas = [frozen_fit.kappa] * len(days)
        b2_gains[draw], m_gains[draw] = _gains(days, moved, b1, kappas, options)
    return {"B2": Placebo(b2_gains), "M": Placebo(m_gains)}


def placebo_mappings(
    ids: list[str], hubs: set[str], draws: int = PLACEBO_DRAWS, seed: int = PLACEBO_SEED
) -> list[dict[str, str]]:
    return permutations(ids, hubs, draws, seed)
