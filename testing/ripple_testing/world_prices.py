import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from ripple_contracts.world import CHANNEL_YARDSTICKS, MARKET_SYMBOL, Channel

type FloatArray = np.ndarray[tuple[int], np.dtype[np.float64]]

MARKET_VOL = 0.010
YARDSTICK_VOL = 0.015
TARGET_VOL = 0.012
START_PRICE = 100.0


@dataclass(frozen=True)
class PlantedEvent:
    event_id: str
    first_session: date
    channel_shocks: Mapping[Channel, float]
    target_extras: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Planted:
    yardstick_betas: Mapping[str, float]
    exposures: Mapping[str, Mapping[Channel, float]]
    events: Sequence[PlantedEvent]


@dataclass(frozen=True)
class SyntheticPanel:
    sessions: tuple[date, ...]
    closes: Mapping[str, FloatArray]

    def position(self, day: date) -> int:
        return self.sessions.index(day)

    def log_returns(self, symbol: str) -> FloatArray:
        prices = self.closes[symbol]
        out: FloatArray = np.diff(np.log(prices), prepend=math.log(START_PRICE))
        return out

    def window_return(self, symbol: str, first_session: date, sessions: int) -> float:
        start = self.position(first_session)
        returns = self.log_returns(symbol)[start : start + sessions]
        if len(returns) < sessions:
            raise ValueError("the window runs past the panel")
        return float(returns.sum())

    def swing(self, symbol: str, end: date, sessions: int, lookback: int) -> float:
        stop = self.position(end) + 1
        returns = self.log_returns(symbol)[max(stop - lookback, 0) : stop]
        sums = np.convolve(returns, np.ones(sessions), mode="valid")
        return float(np.std(sums))


def business_days(start: date, end: date) -> tuple[date, ...]:
    return tuple(d.date() for d in pd.bdate_range(start, end))


def primary_symbol(channel: Channel) -> str:
    return CHANNEL_YARDSTICKS[channel][0]


def _channel_noise(
    rng: np.random.Generator, n: int, noise: float, symbols: Sequence[str]
) -> dict[str, FloatArray]:
    return {s: rng.normal(0.0, YARDSTICK_VOL * noise, n) for s in symbols}


def _plant_channels(
    planted: Planted, position: Mapping[date, int], market: FloatArray, own: dict[str, FloatArray]
) -> None:
    for event in planted.events:
        at = position[event.first_session]
        for channel, shock in event.channel_shocks.items():
            target = market if channel is Channel.EQUITY_RISK else own[primary_symbol(channel)]
            target[at] += shock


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
    own = _channel_noise(rng, n, noise, yardsticks)
    _plant_channels(planted, position, market, own)
    factors = _factors(market, own)
    returns: dict[str, FloatArray] = {MARKET_SYMBOL: market}
    for symbol in yardsticks:
        if symbol != MARKET_SYMBOL:
            returns[symbol] = planted.yardstick_betas[symbol] * market + own[symbol]
    for symbol in sorted(planted.exposures):
        returns[symbol] = _target(rng, planted, symbol, factors, position, noise)
    closes = {s: START_PRICE * np.exp(np.cumsum(r)) for s, r in sorted(returns.items())}
    return SyntheticPanel(sessions=sessions, closes=closes)
