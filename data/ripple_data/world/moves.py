import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ripple_contracts.world import (
    CHANNEL_YARDSTICKS,
    HORIZON_SESSIONS,
    MARKET_SYMBOL,
    AnalogueEvent,
    Channel,
    ChannelMove,
    ChannelPrior,
    EventLibrary,
    Horizon,
    Horizons,
    PositiveHorizons,
)
from ripple_data.world.panel import Floats, WorldPanel, session_day, start_position

LOOKBACK = 500
MIN_LOOKBACK = 120
WINDOW = max(HORIZON_SESSIONS.values())
BIG_NEWS_SIGMAS = 2.0
MIN_NEWS_DAYS = 2
MIN_SUMS = 20


@dataclass(frozen=True)
class Swing:
    beta: float
    swing: dict[Horizon, float]


def channels() -> list[Channel]:
    return sorted(Channel, key=lambda c: c.value)


def orthogonal(channel: Channel) -> bool:
    return channel is not Channel.EQUITY_RISK


def contiguous_swing(x: Floats, h: int) -> float | None:
    sums = np.convolve(x, np.ones(h), mode="valid")
    finite = sums[np.isfinite(sums)]
    if len(finite) < MIN_SUMS:
        return None
    swing = float(np.std(finite))
    return swing if swing > 0 else None


def beta_on(y: Floats, m: Floats) -> float | None:
    keep = np.isfinite(y) & np.isfinite(m)
    centred = m[keep] - m[keep].mean()
    variance = float(np.dot(centred, centred))
    if variance <= 0:
        return None
    return float(np.dot(centred, y[keep] - y[keep].mean()) / variance)


def usual_swing(y: Floats, m: Floats, stop: int, orth: bool) -> Swing | None:
    lo = max(0, stop - LOOKBACK)
    ys, ms = y[lo:stop], m[lo:stop]
    if int((np.isfinite(ys) & np.isfinite(ms)).sum()) < MIN_LOOKBACK:
        return None
    beta = beta_on(ys, ms) if orth else 0.0
    if beta is None:
        return None
    x = ys - beta * ms
    swing: dict[Horizon, float] = {}
    for h, n in HORIZON_SESSIONS.items():
        found = contiguous_swing(x, n)
        if found is None:
            return None
        swing[h] = found
    return Swing(beta=beta, swing=swing)


def window_move(y: Floats, m: Floats, start: int, beta: float) -> dict[Horizon, float] | None:
    yw, mw = y[start : start + WINDOW], m[start : start + WINDOW]
    if len(yw) < WINDOW or not (np.isfinite(yw).all() and np.isfinite(mw).all()):
        return None
    x = yw - beta * mw
    return {h: float(x[:n].sum()) for h, n in HORIZON_SESSIONS.items()}


def scaled_move(y: Floats, m: Floats, start: int, orth: bool) -> dict[Horizon, float] | None:
    swing = usual_swing(y, m, start, orth)
    if swing is None:
        return None
    raw = window_move(y, m, start, swing.beta)
    if raw is None:
        return None
    return {h: raw[h] / swing.swing[h] for h in Horizon}


def horizons(values: dict[Horizon, float]) -> Horizons:
    return Horizons(h1=values[Horizon.H1], h5=values[Horizon.H5], h20=values[Horizon.H20])


def positive(values: dict[Horizon, float]) -> PositiveHorizons:
    return PositiveHorizons(h1=values[Horizon.H1], h5=values[Horizon.H5], h20=values[Horizon.H20])


def event_start(panel: WorldPanel, event: AnalogueEvent) -> int | None:
    sessions = panel.us_sessions
    start = start_position(sessions, event.first_session)
    return start if start + WINDOW <= len(sessions) else None


def _event_moves(panel: WorldPanel, event: AnalogueEvent) -> list[ChannelMove]:
    start = event_start(panel, event)
    if start is None:
        return []
    sessions = panel.us_sessions
    m = panel.returns(MARKET_SYMBOL)
    end = session_day(sessions, start + WINDOW - 1)
    moves = []
    for channel in channels():
        for symbol in CHANNEL_YARDSTICKS[channel]:
            if symbol not in event.yardsticks_available:
                continue
            z = scaled_move(panel.returns(symbol), m, start, orthogonal(channel))
            if z is None:
                continue
            moves.append(
                ChannelMove(
                    event_id=event.event_id,
                    channel=channel,
                    symbol=symbol,
                    move=horizons(z),
                    end_session=end,
                )
            )
            break
    return moves


def channel_moves(panel: WorldPanel, library: EventLibrary) -> list[ChannelMove]:
    return [move for event in library.events for move in _event_moves(panel, event)]


def big_news_starts(panel: WorldPanel) -> list[int]:
    m = panel.returns(MARKET_SYMBOL)
    series = pd.Series(m)
    sigma = series.rolling(LOOKBACK, min_periods=MIN_LOOKBACK).std(ddof=0).shift(1)
    big = (series.abs() >= BIG_NEWS_SIGMAS * sigma).to_numpy()
    last = len(m) - WINDOW
    return [int(i) for i in np.flatnonzero(big) if i <= last]


def _prior(
    panel: WorldPanel, channel: Channel, symbol: str, starts: list[int]
) -> ChannelPrior | None:
    y = panel.returns(symbol)
    m = panel.returns(MARKET_SYMBOL)
    today = usual_swing(y, m, len(y), orthogonal(channel))
    if today is None or not np.isfinite(y[-1]):
        return None
    found = [z for s in starts if (z := scaled_move(y, m, s, orthogonal(channel))) is not None]
    if len(found) < MIN_NEWS_DAYS:
        return None
    mean = {h: math.fsum(z[h] for z in found) / len(found) for h in Horizon}
    spread = {h: float(np.std([z[h] for z in found], ddof=1)) for h in Horizon}
    if any(not s > 0 for s in spread.values()):
        return None
    return ChannelPrior(
        channel=channel,
        symbol=symbol,
        swing=positive(today.swing),
        news_mean=horizons(mean),
        news_sd=positive(spread),
        n_days=len(found),
    )


def channel_priors(panel: WorldPanel) -> list[ChannelPrior]:
    starts = big_news_starts(panel)
    priors = []
    for channel in channels():
        for symbol in CHANNEL_YARDSTICKS[channel]:
            prior = _prior(panel, channel, symbol, starts)
            if prior is not None:
                priors.append(prior)
    return sorted(priors, key=lambda p: (p.channel.value, p.symbol))


def preferred_priors(priors: list[ChannelPrior]) -> dict[Channel, ChannelPrior]:
    chosen: dict[Channel, ChannelPrior] = {}
    for channel in channels():
        for symbol in CHANNEL_YARDSTICKS[channel]:
            found = next((p for p in priors if p.channel is channel and p.symbol == symbol), None)
            if found is not None:
                chosen[channel] = found
                break
    return chosen
