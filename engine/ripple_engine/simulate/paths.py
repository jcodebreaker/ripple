from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ripple_engine.arrays import FloatArray, NodeSlice
from ripple_engine.kernels.sector import sector_exposure
from ripple_engine.kernels.timing import arrival, drift_ramp, player_ramp, started
from ripple_engine.params.draws import Streams
from ripple_engine.plan.model import Model
from ripple_engine.simulate.quantiles import band_quantiles, effect_quantiles
from ripple_engine.simulate.run import Outcome
from ripple_engine.units import PERCENT

BLOCK = 6
WORKERS = 4
DRIFT_LAG = 2


@dataclass(frozen=True)
class Terms:
    fast: FloatArray
    slow: FloatArray
    late: FloatArray


@dataclass(frozen=True)
class PathSummary:
    effect: FloatArray
    total: FloatArray
    final: FloatArray


def node_terms(model: Model, outcome: Outcome) -> Terms:
    layout, shock = model.layout, outcome.primary
    betas = sector_exposure(layout.beta_theme, layout.hub)[None, :]
    fast = betas * shock.f1[:, None] + shock.g
    slow = betas * shock.fd[:, None] + shock.gd
    fast[:, layout.hub] = shock.r1
    slow[:, layout.hub] = shock.drift
    return Terms(fast=fast, slow=slow, late=outcome.sec)


def decision_hours(model: Model) -> float:
    if model.player is None:
        return float(model.layout.t_hours[-1])
    return model.player.player.decision_t_hours


def effect_block(
    model: Model, outcome: Outcome, terms: Terms, nodes: NodeSlice, t_hours: FloatArray
) -> FloatArray:
    layout = model.layout
    onset = layout.onset[nodes]
    lag = layout.lag[nodes]
    gate = started(t_hours, onset)
    fade = arrival(t_hours, onset, outcome.tau[:, lag], outcome.shape[:, lag])
    ramp = np.where(gate, drift_ramp(t_hours)[None, :], 0.0)
    late = player_ramp(t_hours, decision_hours(model), outcome.tau[:, DRIFT_LAG])
    return (
        terms.fast[:, nodes, None] * fade
        + terms.slow[:, nodes, None] * ramp[None, :, :]
        + terms.late[:, nodes, None] * (late[:, None, :] * gate[None, :, :])
    )


def final_effect(model: Model, outcome: Outcome) -> FloatArray:
    terms = node_terms(model, outcome)
    end = model.layout.t_hours[-1:]
    block = effect_block(model, outcome, terms, slice(0, model.layout.n_nodes), end)
    return np.asarray(block[:, :, 0], dtype=np.float64)


def brownian(streams: Streams, entity_id: str, n: int, sessions: FloatArray) -> FloatArray:
    steps = np.sqrt(np.maximum(np.diff(sessions), 0.0))
    shocks = streams.normals(f"noise:{entity_id}", (n, steps.size)) * steps[None, :]
    return np.concatenate([np.zeros((n, 1)), np.cumsum(shocks, axis=1)], axis=1)


def noise_block(model: Model, streams: Streams, recal: FloatArray, nodes: NodeSlice) -> FloatArray:
    layout = model.layout
    ids = layout.node_ids[nodes]
    paths = np.stack([brownian(streams, k, recal.size, layout.sessions) for k in ids], axis=1)
    scale = layout.idio_vol[nodes][None, :, None] * PERCENT * recal[:, None, None]
    return np.asarray(paths * scale, dtype=np.float64)


def _summary_block(
    model: Model, outcome: Outcome, terms: Terms, streams: Streams, recal: FloatArray, start: int
) -> tuple[FloatArray, FloatArray, FloatArray]:
    nodes = slice(start, min(start + BLOCK, model.layout.n_nodes))
    effect = effect_block(model, outcome, terms, nodes, model.layout.t_hours)
    total = effect + noise_block(model, streams, recal, nodes)
    return effect_quantiles(effect), band_quantiles(total), effect[:, :, -1]


def summarise(model: Model, outcome: Outcome, streams: Streams, recal: FloatArray) -> PathSummary:
    terms = node_terms(model, outcome)
    starts = range(0, model.layout.n_nodes, BLOCK)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        parts = list(
            pool.map(lambda s: _summary_block(model, outcome, terms, streams, recal, s), starts)
        )
    return PathSummary(
        effect=np.concatenate([p[0] for p in parts], axis=1),
        total=np.concatenate([p[1] for p in parts], axis=1),
        final=np.concatenate([p[2] for p in parts], axis=1),
    )
