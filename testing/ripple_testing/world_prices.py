from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from ripple_contracts.world import CHANNEL_YARDSTICKS, MARKET_SYMBOL, Channel

type FloatArray = np.ndarray[tuple[int], np.dtype[np.float64]]
type Path = tuple[float, float, float]

MARKET_VOL = 0.010
YARDSTICK_VOL = 0.015
RATE_VOL = 0.06
TARGET_VOL = 0.012
START_PRICE = 100.0
START_LEVEL = 3.0
LEVEL_SYMBOLS = frozenset({"^TNX"})
PATH_SESSIONS = (1, 5, 20)


@dataclass(frozen=True)
class PlantedEvent:
    event_id: str
    first_session: date
    channel_paths: Mapping[Channel, Path]
    target_extras: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Planted:
    yardstick_betas: Mapping[str, float]
    exposures: Mapping[str, Mapping[Channel, float]]
    events: Sequence[PlantedEvent]


def _swing(series: FloatArray, stop: int, sessions: int, lookback: int) -> float:
    window = series[max(stop - lookback, 0) : stop]
    sums = np.convolve(window, np.ones(sessions), mode="valid")
    return float(np.std(sums))


@dataclass(frozen=True)
class SyntheticPanel:
    sessions: tuple[date, ...]
    closes: Mapping[str, FloatArray]

    def position(self, day: date) -> int:
        return self.sessions.index(day)

    def changes(self, symbol: str) -> FloatArray:
        values = self.closes[symbol]
        if symbol in LEVEL_SYMBOLS:
            level: FloatArray = np.diff(values, prepend=START_LEVEL)
            return level
        out: FloatArray = np.diff(np.log(values), prepend=np.log(START_PRICE))
        return out

    def orthogonal(self, symbol: str, end: date, lookback: int) -> FloatArray:
        own = self.changes(symbol)
        if symbol == MARKET_SYMBOL:
            return own
        market = self.changes(MARKET_SYMBOL)
        stop = self.position(end) + 1
        x, y = market[max(stop - lookback, 0) : stop], own[max(stop - lookback, 0) : stop]
        beta = float(np.cov(x, y, bias=True)[0, 1] / np.var(x))
        residual: FloatArray = own - beta * market
        return residual

    def window_sum(self, series: FloatArray, first_session: date, sessions: int) -> float:
        start = self.position(first_session)
        if start + sessions > len(series):
            raise ValueError("the window runs past the panel")
        return float(series[start : start + sessions].sum())

    def swing(self, series: FloatArray, end: date, sessions: int, lookback: int) -> float:
        return _swing(series, self.position(end) + 1, sessions, lookback)


def business_days(start: date, end: date) -> tuple[date, ...]:
    return tuple(d.date() for d in pd.bdate_range(start, end))


def primary_symbol(channel: Channel) -> str:
    return CHANNEL_YARDSTICKS[channel][0]


def _add_path(series: FloatArray, at: int, path: Path) -> None:
    h1, h5, h20 = path
    series[at] += h1
    series[at + 1 : at + 5] += (h5 - h1) / 4.0
    series[at + 5 : at + 20] += (h20 - h5) / 15.0


def _noise(
    rng: np.random.Generator, n: int, noise: float, symbols: Sequence[str]
) -> dict[str, FloatArray]:
    vol = {s: RATE_VOL if s in LEVEL_SYMBOLS else YARDSTICK_VOL for s in symbols}
    return {s: rng.normal(0.0, vol[s] * noise, n) for s in symbols}


def _plant_channels(
    planted: Planted, position: Mapping[date, int], market: FloatArray, own: dict[str, FloatArray]
) -> None:
    for event in planted.events:
        at = position[event.first_session]
        for channel, path in event.channel_paths.items():
            target = market if channel is Channel.EQUITY_RISK else own[primary_symbol(channel)]
            _add_path(target, at, path)


def _factors(market: FloatArray, own: Mapping[str, FloatArray]) -> dict[Channel, FloatArray]:
    factors: dict[Channel, FloatArray] = {Channel.EQUITY_RISK: market}
    for channel in Channel:
        symbol = primary_symbol(channel)
        if channel is not Channel.EQUITY_RISK and symbol in own:
            factors[channel] = own[symbol]
    return factors


def _target(
    rng: np.random.Generator,
    planted: Planted,
    symbol: str,
    factors: Mapping[Channel, FloatArray],
    position: Mapping[date, int],
    noise: float,
) -> FloatArray:
    series: FloatArray = rng.normal(0.0, TARGET_VOL * noise, len(position))
    for channel, coefficient in planted.exposures[symbol].items():
        series = series + coefficient * factors[channel]
    for event in planted.events:
        series[position[event.first_session]] += event.target_extras.get(symbol, 0.0)
    return series


def _closes(symbol: str, changes: FloatArray) -> FloatArray:
    if symbol in LEVEL_SYMBOLS:
        level: FloatArray = START_LEVEL + np.cumsum(changes)
        return level
    price: FloatArray = START_PRICE * np.exp(np.cumsum(changes))
    return price


def synthetic_panel(
    planted: Planted,
    sessions: tuple[date, ...],
    seed: int,
    noise: float = 1.0,
) -> SyntheticPanel:
    rng = np.random.default_rng(seed)
    n = len(sessions)
    position = {d: i for i, d in enumerate(sessions)}
    market: FloatArray = rng.normal(0.0, MARKET_VOL * noise, n)
    yardsticks = sorted(planted.yardstick_betas)
    own = _noise(rng, n, noise, yardsticks)
    _plant_channels(planted, position, market, own)
    factors = _factors(market, own)
    changes: dict[str, FloatArray] = {MARKET_SYMBOL: market}
    for symbol in yardsticks:
        if symbol != MARKET_SYMBOL:
            changes[symbol] = planted.yardstick_betas[symbol] * market + own[symbol]
    for symbol in sorted(planted.exposures):
        changes[symbol] = _target(rng, planted, symbol, factors, position, noise)
    closes = {s: _closes(s, c) for s, c in sorted(changes.items())}
    return SyntheticPanel(sessions=sessions, closes=closes)
