import math
from dataclasses import dataclass

import numpy as np

from ripple_data.killtest.graph import Graph
from ripple_data.killtest.models import SHRINK_DAYS, DayObs, Fit, FloatArray, Options


@dataclass(frozen=True)
class PhiFit:
    phi: dict[str, float]
    se: dict[str, float]
    n: dict[str, int]
    pooled: float
    pooled_se: float


@dataclass(frozen=True)
class KappaFit:
    kappa: dict[str, float]
    se: dict[str, float]
    n: dict[str, int]
    raw: dict[str, float]


def _slope(x: FloatArray, y: FloatArray) -> tuple[float, float]:
    sxx = float(np.dot(x, x))
    if x.size == 0 or sxx <= 0:
        return 0.0, math.nan
    slope = float(np.dot(x, y)) / sxx
    if x.size < 2:
        return slope, math.nan
    rss = float(np.sum((y - slope * x) ** 2))
    return slope, math.sqrt(rss / (x.size - 1) / sxx)


def shrunk_se(n: int, own_se: float, pooled_se: float) -> float:
    weight = n / (n + SHRINK_DAYS)
    own_var = own_se**2 if math.isfinite(own_se) else pooled_se**2
    pooled_var = pooled_se**2
    variance = weight**2 * own_var + (1 - weight) ** 2 * pooled_var
    variance += 2 * weight * (1 - weight) * pooled_var
    return math.sqrt(variance) if math.isfinite(variance) else math.nan


def fit_phi(days: list[DayObs]) -> PhiFit:
    a = np.array([d.hub_day.ar_hub for d in days], dtype=np.float64)
    theta = np.array([d.hub_day.theta for d in days], dtype=np.float64)
    pooled, pooled_se = _slope(a, theta)
    phi: dict[str, float] = {}
    phi_se: dict[str, float] = {}
    counts: dict[str, int] = {}
    for hub in sorted({d.hub_day.hub for d in days}):
        mask = np.array([d.hub_day.hub == hub for d in days])
        own, own_se = _slope(a[mask], theta[mask])
        n = int(mask.sum())
        phi[hub] = (n * own + SHRINK_DAYS * pooled) / (n + SHRINK_DAYS)
        phi_se[hub] = shrunk_se(n, own_se, pooled_se)
        counts[hub] = n
    return PhiFit(phi, phi_se, counts, pooled, pooled_se)


def design(day: DayObs, graph: Graph, types: tuple[str, ...]) -> tuple[FloatArray, FloatArray]:
    features = graph.first_hop(day.hub_day.hub, day.names)
    x = np.column_stack([features[t] * day.hub_day.ar_hub for t in types])
    u = day.y - day.beta_theme * day.theta_target
    return np.asarray(x, dtype=np.float64), u


def _solve(xtx: FloatArray, xtu: FloatArray) -> FloatArray:
    return np.asarray(np.linalg.pinv(xtx) @ xtu, dtype=np.float64)


def clustered_cov(blocks: list[tuple[FloatArray, FloatArray]], coef: FloatArray) -> FloatArray:
    k = coef.size
    bread = np.linalg.pinv(sum((x.T @ x for x, _ in blocks), np.zeros((k, k))))
    meat = np.zeros((k, k))
    for x, u in blocks:
        score = x.T @ (u - x @ coef)
        meat += np.outer(score, score)
    groups = len(blocks)
    rows = sum(x.shape[0] for x, _ in blocks)
    scale = groups / max(1, groups - 1) * (rows - 1) / max(1, rows - k)
    return np.asarray(scale * bread @ meat @ bread, dtype=np.float64)


def fit_kappa(days: list[DayObs], graph: Graph, types: tuple[str, ...]) -> KappaFit:
    blocks = [design(d, graph, types) for d in days]
    k = len(types)
    xtx = sum((x.T @ x for x, _ in blocks), np.zeros((k, k)))
    xtu = sum((x.T @ u for x, u in blocks), np.zeros(k))
    coef = _solve(xtx, xtu)
    cov = clustered_cov(blocks, coef)
    return KappaFit(
        kappa={t: max(0.0, float(coef[i])) for i, t in enumerate(types)},
        se={t: math.sqrt(max(0.0, float(cov[i, i]))) for i, t in enumerate(types)},
        n={t: int(sum(np.count_nonzero(x[:, i]) for x, _ in blocks)) for i, t in enumerate(types)},
        raw={t: float(coef[i]) for i, t in enumerate(types)},
    )


def loo_kappas(days: list[DayObs], graph: Graph, types: tuple[str, ...]) -> list[dict[str, float]]:
    blocks = [design(d, graph, types) for d in days]
    k = len(types)
    parts = [(x.T @ x, x.T @ u) for x, u in blocks]
    xtx = sum((p[0] for p in parts), np.zeros((k, k)))
    xtu = sum((p[1] for p in parts), np.zeros(k))
    found = []
    for part_xtx, part_xtu in parts:
        coef = _solve(xtx - part_xtx, xtu - part_xtu)
        found.append({t: max(0.0, float(coef[i])) for i, t in enumerate(types)})
    return found


def fit_all(days: list[DayObs], graph: Graph, options: Options | None = None) -> Fit:
    chosen = options or Options()
    phi = fit_phi(days)
    kappa = fit_kappa(days, graph, chosen.types)
    return Fit(
        kappa=kappa.kappa,
        kappa_se=kappa.se,
        kappa_n=kappa.n,
        phi=phi.phi,
        phi_se=phi.se,
        phi_n=phi.n,
        phi_pooled=phi.pooled,
        phi_pooled_se=phi.pooled_se,
        n_days=len(days),
        kappa_raw=kappa.raw,
    )


def phi_for(fit: Fit, hub: str) -> float:
    return fit.phi.get(hub, fit.phi_pooled)
