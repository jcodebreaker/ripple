import math
from functools import lru_cache

import numpy as np
from scipy import special

from ripple_contracts.enums import DistKind
from ripple_contracts.models import Dist
from ripple_engine.arrays import FloatArray
from ripple_engine.errors import InvalidSpecError

Z_GRID: FloatArray = np.linspace(-8.5, 8.5, 1025)
U_GRID: FloatArray = np.asarray(special.ndtr(Z_GRID), dtype=np.float64)
REQUIRED = {
    DistKind.POINT: ("value",),
    DistKind.BETA: ("mean", "n_eff"),
    DistKind.BERNOULLI: ("p",),
    DistKind.NORMAL: ("mu", "sigma"),
    DistKind.LOGNORMAL: ("median", "sigma"),
    DistKind.STUDENT_T: ("mu", "sigma", "df"),
}


def check(dist: Dist) -> None:
    missing = [k for k in REQUIRED[dist.kind] if k not in dist.params]
    if missing:
        raise InvalidSpecError(f"{dist.kind} distribution lacks {', '.join(missing)}")


def beta_shape(mean: float, n_eff: float) -> tuple[float, float]:
    return mean * n_eff, (1.0 - mean) * n_eff


def beta_ppf(mean: float, n_eff: float, z: FloatArray) -> FloatArray:
    if mean <= 0.0 or mean >= 1.0 or n_eff <= 0.0:
        return np.full(z.shape, min(1.0, max(0.0, mean)))
    return np.asarray(np.interp(z, Z_GRID, _beta_table(mean, n_eff)), dtype=np.float64)


@lru_cache(maxsize=4096)
def _beta_table(mean: float, n_eff: float) -> FloatArray:
    a, b = beta_shape(mean, n_eff)
    table = np.asarray(special.betaincinv(a, b, U_GRID), dtype=np.float64)
    table.setflags(write=False)
    return table


def _student(params: dict[str, float], u: FloatArray) -> FloatArray:
    t = np.asarray(special.stdtrit(params["df"], u), dtype=np.float64)
    return params["mu"] + params["sigma"] * t


def ppf(dist: Dist, u: FloatArray) -> FloatArray:
    check(dist)
    p = dist.params
    match dist.kind:
        case DistKind.POINT:
            return np.full(u.shape, p["value"])
        case DistKind.BETA:
            z = np.asarray(special.ndtri(u), dtype=np.float64)
            return beta_ppf(p["mean"], p["n_eff"], z)
        case DistKind.BERNOULLI:
            return (u < p["p"]).astype(np.float64)
        case DistKind.NORMAL:
            return p["mu"] + p["sigma"] * np.asarray(special.ndtri(u), dtype=np.float64)
        case DistKind.LOGNORMAL:
            z = np.asarray(special.ndtri(u), dtype=np.float64)
            return p["median"] * np.exp(p["sigma"] * z)
        case DistKind.STUDENT_T:
            return _student(p, u)


def mean(dist: Dist) -> float:
    check(dist)
    p = dist.params
    match dist.kind:
        case DistKind.POINT:
            return p["value"]
        case DistKind.BETA:
            return p["mean"]
        case DistKind.BERNOULLI:
            return p["p"]
        case DistKind.LOGNORMAL:
            return p["median"] * math.exp(p["sigma"] ** 2 / 2.0)
        case DistKind.NORMAL | DistKind.STUDENT_T:
            return p["mu"]


def truncated_normal_ppf(mu: float, sigma: float, u: FloatArray) -> FloatArray:
    if sigma <= 0.0:
        return np.full(u.shape, max(mu, 0.0))
    floor = float(special.ndtr(-mu / sigma))
    lifted = np.clip(floor + u * (1.0 - floor), 1e-300, 1.0 - 1e-16)
    return np.maximum(mu + sigma * np.asarray(special.ndtri(lifted), dtype=np.float64), 0.0)


def truncated_normal_mean(mu: float, sigma: float) -> float:
    if sigma <= 0.0:
        return max(mu, 0.0)
    alpha = -mu / sigma
    tail = float(special.ndtr(-alpha))
    if tail <= 0.0:
        return 0.0
    density = math.exp(-0.5 * alpha * alpha) / math.sqrt(2.0 * math.pi)
    return mu + sigma * density / tail
