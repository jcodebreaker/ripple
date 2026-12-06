import math
from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import Window
from ripple_contracts.models import EventRecord, ScenarioSpec, Shock
from ripple_contracts.refs import ANALOGUES
from ripple_contracts.registry import Template
from ripple_engine.arrays import FloatArray
from ripple_engine.kernels.base import Context, Moves
from ripple_engine.params.draws import Draws
from ripple_engine.params.windows import WINDOW_SOURCES
from ripple_engine.units import PERCENT, TRADING_DAYS

MIN_EVENTS = 3
MIN_SCALE = 0.5
MIN_DF = 2.5
FALLBACK_SCALE = 1.5
DRIFT_SESSIONS = 20.0
SCALE_FLOOR = 0.25
SCALE_CAP = 3.0


@dataclass(frozen=True)
class TParams:
    mu: float
    scale: float
    df: float
    fallback: bool


@dataclass(frozen=True)
class ReactionStats:
    windows: dict[Window, TParams]
    n_events: int

    @property
    def few(self) -> bool:
        return self.n_events < MIN_EVENTS or any(t.fallback for t in self.windows.values())


def shock_features(shock: Shock) -> dict[str, str]:
    features = dict(shock.features)
    features.setdefault("onset", shock.onset.value)
    if shock.successor is not None:
        features.setdefault("successor", shock.successor.value)
    return features


def distance(features: dict[str, str], other: dict[str, str]) -> int:
    return sum(1 for k in sorted(features.keys() & other.keys()) if features[k] != other[k])


def analogue_events(spec: ScenarioSpec) -> list[EventRecord]:
    slot = next((s for s in spec.slots if s.slot_id == str(ANALOGUES)), None)
    if slot is None or slot.analogues is None:
        return list(spec.events)
    wanted = set(slot.analogues.event_ids)
    return [e for e in spec.events if e.event_id in wanted]


def _z(event: EventRecord, key: Window) -> float | None:
    series, window = WINDOW_SOURCES[key]
    for reaction in event.reactions:
        if reaction.series == series and reaction.window == window:
            return reaction.z
    return None


def _pairs(events: list[EventRecord], key: Window) -> list[tuple[EventRecord, float]]:
    return [(e, z) for e in events for z in [_z(e, key)] if z is not None]


def fit_window(
    analogues: list[EventRecord],
    peers: list[EventRecord],
    features: dict[str, str],
    key: Window,
    gamma: float,
    kappa0: float,
) -> TParams:
    pairs = _pairs(analogues, key)
    if len(pairs) < MIN_EVENTS:
        return TParams(mu=0.0, scale=FALLBACK_SCALE, df=MIN_DF, fallback=True)
    w = np.array([math.exp(-gamma * distance(features, e.features)) for e, _ in pairs])
    z = np.array([v for _, v in pairs])
    n_eff = float(w.sum() ** 2 / np.square(w).sum())
    mu_a = float(np.average(z, weights=w))
    s_a = math.sqrt(float(np.average(np.square(z - mu_a), weights=w)))
    class_z = [v for _, v in _pairs(peers, key)]
    mu_class = float(np.mean(class_z))
    mu_post = (n_eff * mu_a + kappa0 * mu_class) / (n_eff + kappa0)
    scale = max(s_a, MIN_SCALE) * math.sqrt(1.0 + 1.0 / n_eff)
    return TParams(mu=mu_post, scale=scale, df=max(n_eff - 1.0, MIN_DF), fallback=False)


def reaction_stats(spec: ScenarioSpec, gamma: float, kappa0: float) -> ReactionStats:
    analogues = analogue_events(spec)
    peers = [e for e in spec.events if e.shock_class == spec.shock.shock_class]
    features = shock_features(spec.shock)
    windows = {k: fit_window(analogues, peers, features, k, gamma, kappa0) for k in Window}
    return ReactionStats(windows=windows, n_events=len(analogues))


def magnitude_scale(size: str, magnitude: FloatArray, m_ref: FloatArray) -> FloatArray:
    if size == "unsized":
        return np.ones_like(magnitude)
    ratio = np.clip(magnitude / np.maximum(m_ref, 1e-12), SCALE_FLOOR, SCALE_CAP)
    return np.where(magnitude > 0.0, ratio, 0.0)


def kept_share(template: Template, draws: Draws) -> FloatArray:
    scale = magnitude_scale(template.size, draws.magnitude, draws.params.reaction.m_ref)
    return (1.0 - draws.priced_in) * scale


def hub_reaction(context: Context) -> Moves:
    layout, draws, template = context.layout, context.draws, context.template
    sigma = float(layout.implied_vol[layout.hub]) / math.sqrt(TRADING_DAYS) * PERCENT
    r1 = draws.z[template.hub.reaction] * sigma * context.kept
    drift = draws.z[template.hub.drift] * sigma * math.sqrt(DRIFT_SESSIONS) * context.kept
    return Moves(reaction=r1, drift=drift)


def observed_move(move: float, n: int) -> FloatArray:
    return np.full(n, move, dtype=np.float64)
