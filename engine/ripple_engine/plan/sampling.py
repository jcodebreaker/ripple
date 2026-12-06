import hashlib
from collections.abc import Callable
from dataclasses import replace

import numpy as np

from ripple_contracts.dists import Dist, Normal, StudentT, StudentTParams
from ripple_contracts.enums import DistKind, Stage, Window
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import (
    ANALOGUES,
    MAGNITUDE,
    PRICED_IN,
    THEME_GAIN,
    EdgeField,
    EdgeSlot,
    PolicySlot,
    ShockSlot,
    SlotRef,
    ThemeSlot,
)
from ripple_engine.arrays import FloatArray
from ripple_engine.kernels.hub_reaction import TParams
from ripple_engine.params import dists
from ripple_engine.params.draws import Draws, Streams
from ripple_engine.params.resolve import Param
from ripple_engine.plan.model import Model


def simulation_seed(spec: ScenarioSpec, stage: Stage | str, n_runs: int) -> int:
    digest = hashlib.sha256(f"{spec.input_hash}:{stage}:{n_runs}".encode()).hexdigest()
    return int(digest[:15], 16)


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


def edge_dists(model: Model, field: EdgeField) -> tuple[Dist | None, ...]:
    match field:
        case "exposure":
            return model.exposure
        case "exists":
            return model.exists
        case "sign":
            return model.sign
        case "reach":
            return model.reach
        case "gain":
            return model.gain


def _edge_value(field: EdgeField, value: FloatArray) -> FloatArray:
    match field:
        case "sign":
            return 2.0 * value - 1.0
        case "gain":
            return value
        case "exposure" | "exists" | "reach":
            return np.clip(value, 0.0, 1.0)


def _edge_column(
    model: Model, streams: Streams, n: int, index: int, suffix: EdgeField
) -> FloatArray:
    edge = model.layout.edges[index]
    dist = edge_dists(model, suffix)[index]
    if dist is None:
        return np.ones(n)
    return _edge_value(
        suffix, dists.ppf(dist, streams.uniforms(str(EdgeSlot(edge.ref, suffix)), n))
    )


def _edge_matrix(model: Model, streams: Streams, n: int, suffix: EdgeField) -> FloatArray:
    if all(d is None for d in edge_dists(model, suffix)):
        return np.ones((n, len(model.layout.edges)))
    columns = [_edge_column(model, streams, n, i, suffix) for i in range(len(model.layout.edges))]
    return np.column_stack(columns)


def _theme_gain(model: Model, streams: Streams, n: int) -> FloatArray:
    if model.theme_gain is None:
        return np.ones(n)
    return dists.ppf(model.theme_gain, streams.uniforms(str(THEME_GAIN), n))


def _priced_in(model: Model, streams: Streams, n: int) -> FloatArray:
    return np.clip(dists.ppf(model.priced_in, streams.uniforms(str(PRICED_IN), n)), 0.0, 1.0)


def _magnitude(model: Model, streams: Streams, n: int) -> FloatArray:
    return dists.ppf(model.magnitude, streams.uniforms(str(MAGNITUDE), n))


def _z(model: Model, streams: Streams, n: int) -> dict[Window, FloatArray]:
    windows = model.reaction.windows
    return {k: _t_draw(t, streams.uniforms(f"{ANALOGUES}:{k}", n)) for k, t in windows.items()}


def draw(model: Model, streams: Streams, n: int) -> Draws:
    return Draws(
        n=n,
        exposure=_edge_matrix(model, streams, n, "exposure"),
        exists=_edge_matrix(model, streams, n, "exists"),
        sign=_edge_matrix(model, streams, n, "sign"),
        reach=_edge_matrix(model, streams, n, "reach"),
        gain=_edge_matrix(model, streams, n, "gain"),
        theme_gain=_theme_gain(model, streams, n),
        priced_in=_priced_in(model, streams, n),
        magnitude=_magnitude(model, streams, n),
        z=_z(model, streams, n),
        policy_u=streams.uniforms("player:policy", n),
        policy_expected=False,
        params=model.params.map(lambda p: param_draw(p, streams.uniforms(f"param:{p.name}", n))),
    )


def edge_draws(draws: Draws, field: EdgeField) -> FloatArray:
    match field:
        case "exposure":
            return draws.exposure
        case "exists":
            return draws.exists
        case "sign":
            return draws.sign
        case "reach":
            return draws.reach
        case "gain":
            return draws.gain


def _set_edge(
    draws: Draws, model: Model, ref: EdgeSlot, value: Callable[[int], FloatArray]
) -> Draws:
    edges = [e.ref for e in model.layout.edges]
    if ref.edge not in edges:
        return draws
    index = edges.index(ref.edge)
    changed = edge_draws(draws, ref.field).copy()
    changed[:, index] = value(index)
    match ref.field:
        case "exposure":
            return replace(draws, exposure=changed)
        case "exists":
            return replace(draws, exists=changed)
        case "sign":
            return replace(draws, sign=changed)
        case "reach":
            return replace(draws, reach=changed)
        case "gain":
            return replace(draws, gain=changed)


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
        case ThemeSlot():
            return replace(draws, theme_gain=_theme_gain(model, streams, draws.n))
    return draws


def _edge_mean(field: EdgeField, dist: Dist | None) -> float:
    if dist is None:
        return 1.0
    value = dists.mean(dist)
    return 2.0 * value - 1.0 if field == "sign" else value


def _edge_means(model: Model, suffix: EdgeField) -> FloatArray:
    values = [_edge_mean(suffix, d) for d in edge_dists(model, suffix)]
    return np.array([values]) if values else np.zeros((1, 0))


def _theme_mean(model: Model) -> float:
    return 1.0 if model.theme_gain is None else dists.mean(model.theme_gain)


def mean_draws(model: Model) -> Draws:
    return Draws(
        n=1,
        exposure=_edge_means(model, "exposure"),
        exists=_edge_means(model, "exists"),
        sign=_edge_means(model, "sign"),
        reach=_edge_means(model, "reach"),
        gain=_edge_means(model, "gain"),
        theme_gain=np.array([_theme_mean(model)]),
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
        case ThemeSlot():
            return replace(draws, theme_gain=np.full(n, _theme_mean(model)))
