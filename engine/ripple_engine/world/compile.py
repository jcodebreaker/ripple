import math
from dataclasses import dataclass

import numpy as np

from ripple_contracts.world import (
    HORIZON_SESSIONS,
    Channel,
    ChannelModifier,
    Horizon,
    WorldSpec,
    analogue_probabilities,
    channel_modifier,
    neutral_modifier,
)
from ripple_contracts.world.spec import analogue_match
from ripple_engine.arrays import BoolArray, FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.factor import ChannelGate, FactorModel

CHANNELS: tuple[Channel, ...] = tuple(sorted(Channel, key=lambda c: c.value))
HORIZONS: tuple[Horizon, ...] = tuple(Horizon)


@dataclass(frozen=True)
class WorldPlan:
    model: FactorModel
    n_eff: dict[Channel, float]
    analogue_ids: dict[Channel, list[str]]


def _gate(spec: WorldSpec) -> ChannelGate:
    judged = {j.channel: channel_modifier(j) for j in spec.judgements}
    mods: list[ChannelModifier] = [judged.get(c, neutral_modifier()) for c in CHANNELS]
    return ChannelGate(
        active=np.array([m.active for m in mods], dtype=np.bool_),
        p_reach=np.array([m.p_reach for m in mods]),
        p_flip=np.array([m.p_flip for m in mods]),
        gain=np.array([m.gain for m in mods]),
        h1_share=np.array([m.h1_share for m in mods]),
    )


def _horizon_rows(rows: list[list[float]]) -> FloatArray:
    return np.asarray(rows, dtype=np.float64).reshape(len(rows), len(HORIZONS))


def _history(spec: WorldSpec, events: dict[str, int]) -> tuple[FloatArray, BoolArray]:
    moves = np.zeros((len(events), len(CHANNELS), len(HORIZONS)))
    present = np.zeros((len(events), len(CHANNELS)), dtype=np.bool_)
    column = {c: i for i, c in enumerate(CHANNELS)}
    for move in spec.channel_moves:
        k, c = events[move.event_id], column[move.channel]
        moves[k, c, :] = [move.move.at(h) for h in HORIZONS]
        present[k, c] = True
    return moves, present


@dataclass(frozen=True)
class TargetArrays:
    record: FloatArray
    has_entry: BoolArray
    coefficients: FloatArray


def _targets(spec: WorldSpec, events: dict[str, int]) -> TargetArrays:
    n_targets, n_events = len(spec.targets), len(events)
    record = np.zeros((n_targets, n_events, len(HORIZONS)))
    has_entry = np.zeros((n_targets, n_events), dtype=np.bool_)
    coefficients = np.zeros((n_targets, len(CHANNELS)))
    for t, target in enumerate(spec.targets):
        for entry in target.record.entries:
            record[t, events[entry.event_id], :] = [entry.move.at(h) for h in HORIZONS]
            has_entry[t, events[entry.event_id]] = True
        for c, channel in enumerate(CHANNELS):
            coefficients[t, c] = target.sensitivity.coefficients.get(channel, 0.0)
    return TargetArrays(record=record, has_entry=has_entry, coefficients=coefficients)


def compile_world(spec: WorldSpec, prior_events: float) -> WorldPlan:
    if not spec.analogues:
        raise InvalidSpecError("a world run needs at least one analogue event")
    matches = {a.event_id: analogue_match(spec, a) for a in spec.analogues}
    try:
        ordered = analogue_probabilities(matches)
    except ValueError as error:
        raise InvalidSpecError(str(error)) from error
    events = {event_id: k for k, (event_id, _) in enumerate(ordered)}
    moves, present = _history(spec, events)
    match = np.array([matches[event_id] for event_id, _ in ordered])
    n_eff = [math.fsum(match[present[:, c]].tolist()) for c in range(len(CHANNELS))]
    mass = math.fsum(match.tolist())
    priors = {p.channel: p for p in spec.channel_priors}
    targets = _targets(spec, events)
    model = FactorModel(
        channels=tuple(c.value for c in CHANNELS),
        target_ids=tuple(t.target_id for t in spec.targets),
        probabilities=np.array([p for _, p in ordered]),
        moves=moves,
        present=present,
        keep=mass / (mass + prior_events),
        prior_mean=_horizon_rows([[priors[c].news_mean.at(h) for h in HORIZONS] for c in CHANNELS]),
        prior_sd=_horizon_rows([[priors[c].news_sd.at(h) for h in HORIZONS] for c in CHANNELS]),
        swing=_horizon_rows([[priors[c].swing.at(h) for h in HORIZONS] for c in CHANNELS]),
        gate=_gate(spec),
        market=CHANNELS.index(Channel.EQUITY_RISK),
        sessions=np.array([float(HORIZON_SESSIONS[h]) for h in HORIZONS]),
        coefficients=targets.coefficients,
        residual_scale=np.array([t.sensitivity.residual.scale for t in spec.targets]),
        residual_df=np.array([t.sensitivity.residual.df for t in spec.targets]),
        record=targets.record,
        has_entry=targets.has_entry,
        record_weight=np.array([t.record_weight for t in spec.targets]),
        relative=np.array([t.record.market_id is not None for t in spec.targets], dtype=np.bool_),
    )
    ids = list(events)
    return WorldPlan(
        model=model,
        n_eff={c: n_eff[i] for i, c in enumerate(CHANNELS)},
        analogue_ids={
            c: [ids[k] for k in np.flatnonzero(present[:, i])] for i, c in enumerate(CHANNELS)
        },
    )
