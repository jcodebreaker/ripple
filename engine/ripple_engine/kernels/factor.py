from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import numpy as np
from scipy import special

from ripple_contracts.world import record_stream
from ripple_engine.arrays import BoolArray, FloatArray, IntArray
from ripple_engine.params.draws import Streams

type RecordPath = Literal["mix", "channel", "record"]

ANALOGUE_STREAM = "analogue"


@dataclass(frozen=True)
class ChannelGate:
    active: BoolArray
    p_reach: FloatArray
    p_flip: FloatArray
    gain: FloatArray
    h1_share: FloatArray


@dataclass(frozen=True)
class FactorModel:
    channels: tuple[str, ...]
    target_ids: tuple[str, ...]
    probabilities: FloatArray
    moves: FloatArray
    present: BoolArray
    keep: float
    prior_mean: FloatArray
    prior_sd: FloatArray
    swing: FloatArray
    gate: ChannelGate
    market: int
    coefficients: FloatArray
    residual_scale: FloatArray
    residual_df: FloatArray
    sessions: FloatArray
    record: FloatArray
    has_entry: BoolArray
    record_weight: FloatArray
    relative: BoolArray


@dataclass(frozen=True)
class FactorOutcome:
    analogue: IntArray
    channels: FloatArray
    from_history: BoolArray
    channel_part: FloatArray
    market_part: FloatArray
    residual: FloatArray
    on_record: BoolArray
    targets: FloatArray


@dataclass(frozen=True)
class Analogues:
    index: IntArray
    within: FloatArray


def draw_analogues(model: FactorModel, streams: Streams, n: int) -> Analogues:
    cdf = np.cumsum(model.probabilities)
    cdf[-1] = 1.0
    u = streams.uniforms(ANALOGUE_STREAM, n)
    index = np.minimum(np.searchsorted(cdf, u, side="right"), cdf.size - 1).astype(np.int64)
    start = np.concatenate(([0.0], cdf[:-1]))[index]
    within = np.clip((u - start) / model.probabilities[index], 0.0, np.nextafter(1.0, 0.0))
    return Analogues(index=index, within=within)


def _flip(model: FactorModel, streams: Streams, c: int, n: int) -> FloatArray:
    p = float(model.gate.p_flip[c])
    if p <= 0.0:
        return np.ones(n)
    flipped = streams.uniforms(f"flip:{model.channels[c]}", n) < p
    return np.where(flipped, -1.0, 1.0)


def _reached(model: FactorModel, streams: Streams, c: int, n: int) -> FloatArray:
    p = float(model.gate.p_reach[c])
    if p >= 1.0:
        return np.ones(n)
    return (streams.uniforms(f"reach:{model.channels[c]}", n) < p).astype(np.float64)


def _channel(
    model: FactorModel, streams: Streams, c: int, analogue: IntArray, from_history: BoolArray
) -> FloatArray:
    n = analogue.size
    eps = np.asarray(special.ndtri(streams.uniforms(f"prior:{model.channels[c]}", n)))
    prior = model.prior_mean[c] + model.prior_sd[c] * eps[:, None]
    base = np.where(from_history[:, None], model.moves[analogue, c, :], prior)
    scale = _flip(model, streams, c, n) * _reached(model, streams, c, n) * model.gate.gain[c]
    moved = base * scale[:, None]
    moved[:, 0] *= model.gate.h1_share[c]
    return np.asarray(moved * model.swing[c], dtype=np.float64)


def history_choice(model: FactorModel, drawn: Analogues) -> BoolArray:
    history = drawn.within < model.keep
    return np.asarray(model.present[drawn.index, :] & history[:, None], dtype=np.bool_)


def channel_moves(
    model: FactorModel, streams: Streams, drawn: Analogues, from_history: BoolArray
) -> FloatArray:
    n = drawn.index.size
    out = np.zeros((n, len(model.channels), model.sessions.size))
    for c in range(len(model.channels)):
        if model.gate.active[c]:
            out[:, c, :] = _channel(model, streams, c, drawn.index, from_history[:, c])
    return out


@lru_cache(maxsize=64)
def _t_strata(df: float, n: int) -> FloatArray:
    middles = (np.arange(n, dtype=np.float64) + 0.5) / n
    table = np.asarray(special.stdtrit(df, middles), dtype=np.float64)
    table.setflags(write=False)
    return table


def _t_draws(streams: Streams, name: str, df: float, n: int) -> FloatArray:
    return _t_strata(df, n)[streams.generator(name).permutation(n)]


def residuals(model: FactorModel, streams: Streams, n: int) -> FloatArray:
    steps = np.sqrt(np.diff(model.sessions, prepend=0.0))
    out = np.empty((n, len(model.target_ids), steps.size))
    for t, target_id in enumerate(model.target_ids):
        df = float(model.residual_df[t])
        for h in range(steps.size):
            out[:, t, h] = _t_draws(streams, f"residual:{target_id}:{h}", df, n)
        out[:, t, :] = np.cumsum(out[:, t, :] * steps * model.residual_scale[t], axis=1)
    return out


def cell_position(within: FloatArray, keep: float) -> FloatArray:
    if keep <= 0.0 or keep >= 1.0:
        return within
    inside = within < keep
    return np.where(inside, within / keep, (within - keep) / (1.0 - keep))


def record_uniforms(model: FactorModel, streams: Streams, t: int, drawn: Analogues) -> FloatArray:
    offset = streams.generator(record_stream(model.target_ids[t])).random()
    position = cell_position(drawn.within, model.keep)
    return np.asarray(np.mod(position + offset, 1.0), dtype=np.float64)


def _takes(
    model: FactorModel, streams: Streams, t: int, drawn: Analogues, path: RecordPath
) -> BoolArray:
    entry = np.asarray(model.has_entry[t, drawn.index], dtype=np.bool_)
    if path == "record":
        return entry
    u = record_uniforms(model, streams, t, drawn)
    return np.asarray(entry & (u < model.record_weight[t]), dtype=np.bool_)


def target_moves(
    model: FactorModel,
    streams: Streams,
    drawn: Analogues,
    channels: FloatArray,
    from_history: BoolArray,
    path: RecordPath,
) -> FactorOutcome:
    analogue = drawn.index
    n = analogue.size
    channel_part = np.moveaxis(np.matmul(np.moveaxis(channels, 2, 1), model.coefficients.T), 1, 2)
    beta = model.coefficients[:, model.market]
    market_part = beta[None, :, None] * channels[:, model.market, :][:, None, :]
    residual = residuals(model, streams, n)
    targets = channel_part + residual
    on_record = np.zeros((n, len(model.target_ids)), dtype=np.bool_)
    for t in range(len(model.target_ids)):
        weighted = path == "record" or model.record_weight[t] > 0.0
        if path == "channel" or not weighted:
            continue
        take = _takes(model, streams, t, drawn, path)
        market = market_part[:, t, :] if model.relative[t] else 0.0
        record = model.record[t, analogue, :] + market
        targets[:, t, :] = np.where(take[:, None], record, targets[:, t, :])
        on_record[:, t] = take
    return FactorOutcome(
        analogue=analogue,
        channels=channels,
        from_history=from_history,
        channel_part=channel_part,
        market_part=market_part,
        residual=residual,
        on_record=on_record,
        targets=targets,
    )


def simulate_factor(
    model: FactorModel, streams: Streams, n: int, path: RecordPath = "mix"
) -> FactorOutcome:
    drawn = draw_analogues(model, streams, n)
    from_history = history_choice(model, drawn)
    channels = channel_moves(model, streams, drawn, from_history)
    return target_moves(model, streams, drawn, channels, from_history, path)
