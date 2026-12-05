import hashlib
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np

from ripple_contracts.dists import Normal, StudentT, StudentTParams
from ripple_contracts.enums import DistKind, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import (
    ANALOGUES,
    MAGNITUDE,
    PRICED_IN,
    EdgeField,
    EdgeSlot,
    PolicySlot,
    ShockSlot,
    SlotRef,
)
from ripple_engine import dists
from ripple_engine.arrays import FloatArray
from ripple_engine.base_reaction import TParams
from ripple_engine.model import Model
from ripple_engine.parameters import Kernels, Param

U_EDGE = 1e-15


def simulation_seed(spec: ScenarioSpec, stage: Stage | str, n_runs: int) -> int:
    digest = hashlib.sha256(f"{spec.input_hash}:{stage}:{n_runs}".encode()).hexdigest()
    return int(digest[:15], 16)


def _key(name: str) -> int:
    return int(hashlib.sha256(name.encode()).hexdigest()[:16], 16)


class Streams:
    def __init__(self, seed: int) -> None:
        self.seed = seed
        self._root = np.random.SeedSequence(seed)

    def generator(self, name: str) -> np.random.Generator:
        child = np.random.SeedSequence(self._root.entropy, spawn_key=(_key(name),))
        return np.random.Generator(np.random.PCG64(child))

    def uniforms(self, name: str, n: int) -> FloatArray:
        rng = self.generator(name)
        strata = rng.permutation(n).astype(np.float64)
        return np.clip((strata + rng.random(n)) / n, U_EDGE, 1.0 - U_EDGE)

    def normals(self, name: str, shape: tuple[int, int]) -> FloatArray:
        return self.generator(name).standard_normal(shape)


@dataclass(frozen=True)
class Draws:
    n: int
    exposure: FloatArray
    exists: FloatArray
    sign: FloatArray
    priced_in: FloatArray
    magnitude: FloatArray
    z: dict[str, FloatArray]
    policy_u: FloatArray
    policy_expected: bool
    params: Kernels[FloatArray]


def param_draw(param: Param, u: FloatArray) -> FloatArray:
    dist = param.dist
    if param.truncated and isinstance(dist, Normal):
        return dists.truncated_normal_ppf(dist.params.mu, dist.params.sigma, u)
    value = dists.ppf(dist, u)
    if param.clip is not None:
        low, high = param.clip
        return np.clip(value, low, high)
    return value


def param_mean(param: Param) -> float:
    dist = param.dist
    if param.truncated and isinstance(dist, Normal):
        return dists.truncated_normal_mean(dist.params.mu, dist.params.sigma)
    value = dists.mean(dist)
    if param.clip is not None:
        low, high = param.clip
        return min(high, max(low, value))
    return value


def _t_draw(t: TParams, u: FloatArray) -> FloatArray:
    return dists.ppf(
        StudentT(kind=DistKind.STUDENT_T, params=StudentTParams(mu=t.mu, sigma=t.scale, df=t.df)), u
    )


def _edge_column(
    model: Model, streams: Streams, n: int, index: int, suffix: EdgeField
) -> FloatArray:
    edge = model.layout.edges[index]
    dist = {"exposure": model.exposure, "exists": model.exists, "sign": model.sign}[suffix][index]
    if dist is None:
        return np.ones(n)
    value = dists.ppf(dist, streams.uniforms(str(EdgeSlot(edge.ref, suffix)), n))
    return 2.0 * value - 1.0 if suffix == "sign" else np.clip(value, 0.0, 1.0)


def _edge_matrix(model: Model, streams: Streams, n: int, suffix: EdgeField) -> FloatArray:
    columns = [_edge_column(model, streams, n, i, suffix) for i in range(len(model.layout.edges))]
    return np.column_stack(columns) if columns else np.zeros((n, 0))


def _priced_in(model: Model, streams: Streams, n: int) -> FloatArray:
    return np.clip(dists.ppf(model.priced_in, streams.uniforms(str(PRICED_IN), n)), 0.0, 1.0)


def _magnitude(model: Model, streams: Streams, n: int) -> FloatArray:
    return dists.ppf(model.magnitude, streams.uniforms(str(MAGNITUDE), n))


def _z(model: Model, streams: Streams, n: int) -> dict[str, FloatArray]:
    windows = model.reaction.windows
    return {k: _t_draw(t, streams.uniforms(f"{ANALOGUES}:{k}", n)) for k, t in windows.items()}


def draw(model: Model, streams: Streams, n: int) -> Draws:
    return Draws(
        n=n,
        exposure=_edge_matrix(model, streams, n, "exposure"),
        exists=_edge_matrix(model, streams, n, "exists"),
        sign=_edge_matrix(model, streams, n, "sign"),
        priced_in=_priced_in(model, streams, n),
        magnitude=_magnitude(model, streams, n),
        z=_z(model, streams, n),
        policy_u=streams.uniforms("player:policy", n),
        policy_expected=False,
        params=model.params.map(lambda p: param_draw(p, streams.uniforms(f"param:{p.name}", n))),
    )


def _set_edge(
    draws: Draws, model: Model, ref: EdgeSlot, value: Callable[[int], FloatArray]
) -> Draws:
    edges = [e.ref for e in model.layout.edges]
    if ref.edge not in edges:
        return draws
    index = edges.index(ref.edge)
    matrix = {"exposure": draws.exposure, "exists": draws.exists, "sign": draws.sign}[ref.field]
    changed = matrix.copy()
    changed[:, index] = value(index)
    if ref.field == "exposure":
        return replace(draws, exposure=changed)
    if ref.field == "exists":
        return replace(draws, exists=changed)
    return replace(draws, sign=changed)


def _redraw_edge(draws: Draws, model: Model, streams: Streams, ref: EdgeSlot) -> Draws:
    return _set_edge(
        draws, model, ref, lambda i: _edge_column(model, streams, draws.n, i, ref.field)
    )


def redraw(draws: Draws, model: Model, streams: Streams, ref: SlotRef) -> Draws:
    match ref:
        case ShockSlot(field="priced_in"):
            return replace(draws, priced_in=_priced_in(model, streams, draws.n))
        case ShockSlot(field="magnitude"):
            return replace(draws, magnitude=_magnitude(model, streams, draws.n))
        case ShockSlot(field="analogues"):
            return replace(draws, z=_z(model, streams, draws.n))
        case EdgeSlot():
            return _redraw_edge(draws, model, streams, ref)
    return draws


def _edge_means(model: Model, suffix: EdgeField) -> FloatArray:
    values = []
    for exposure, exists, sign in zip(model.exposure, model.exists, model.sign, strict=True):
        if suffix == "sign":
            values.append(1.0 if sign is None else 2.0 * dists.mean(sign) - 1.0)
        else:
            values.append(dists.mean(exposure if suffix == "exposure" else exists))
    return np.array([values]) if values else np.zeros((1, 0))


def mean_draws(model: Model) -> Draws:
    return Draws(
        n=1,
        exposure=_edge_means(model, "exposure"),
        exists=_edge_means(model, "exists"),
        sign=_edge_means(model, "sign"),
        priced_in=np.array([dists.mean(model.priced_in)]),
        magnitude=np.array([dists.mean(model.magnitude)]),
        z={k: np.array([t.mu]) for k, t in model.reaction.windows.items()},
        policy_u=np.array([0.5]),
        policy_expected=True,
        params=model.params.map(lambda p: np.array([param_mean(p)])),
    )


def _fix_edge(draws: Draws, model: Model, ref: EdgeSlot) -> Draws:
    means = _edge_means(model, ref.field)[0]
    return _set_edge(draws, model, ref, lambda i: np.full(draws.n, means[i]))


def fix_slot(draws: Draws, model: Model, ref: SlotRef) -> Draws:
    n = draws.n
    match ref:
        case ShockSlot(field="priced_in"):
            return replace(draws, priced_in=np.full(n, dists.mean(model.priced_in)))
        case ShockSlot(field="magnitude"):
            return replace(draws, magnitude=np.full(n, dists.mean(model.magnitude)))
        case ShockSlot():
            z = {k: np.full(n, t.mu) for k, t in model.reaction.windows.items()}
            return replace(draws, z=z)
        case PolicySlot():
            return replace(draws, policy_expected=True)
        case EdgeSlot():
            return _fix_edge(draws, model, ref)
