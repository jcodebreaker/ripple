from dataclasses import dataclass
from functools import cached_property

import pandas as pd

from ripple_contracts.enums import Calendar
from ripple_contracts.models import Bar
from ripple_data.errors import InsufficientHistoryError
from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import abnormal, log_returns, pair_with_previous, rolling_slope

MARKET_SYMBOLS = {
    Calendar.US: "SPY",
    Calendar.TW: "^TWII",
    Calendar.KR: "^KS11",
    Calendar.JP: "^N225",
}
THEME_SYMBOL = "SOXX"
FACTOR_SYMBOLS = (*MARKET_SYMBOLS.values(), THEME_SYMBOL)
SUFFIX_CALENDARS = {".TW": Calendar.TW, ".TWO": Calendar.TW, ".KS": Calendar.KR, ".T": Calendar.JP}


INDEX_CALENDARS = {symbol: calendar for calendar, symbol in MARKET_SYMBOLS.items()}


def calendar_for_symbol(symbol: str) -> Calendar:
    if symbol.upper() in INDEX_CALENDARS:
        return INDEX_CALENDARS[symbol.upper()]
    for suffix, calendar in SUFFIX_CALENDARS.items():
        if symbol.upper().endswith(suffix):
            return calendar
    return Calendar.US


@dataclass(frozen=True)
class SymbolModel:
    symbol: str
    calendar: Calendar
    r: FloatSeries
    ar: FloatSeries
    beta_market: FloatSeries
    theta: FloatSeries
    beta_theme: FloatSeries
    resid: FloatSeries


def closes_from_bars(bars: list[Bar]) -> dict[str, FloatSeries]:
    grouped: dict[str, list[Bar]] = {}
    for bar in bars:
        grouped.setdefault(bar.symbol, []).append(bar)
    return {
        symbol: pd.Series(
            [b.adj_close for b in rows],
            index=pd.DatetimeIndex([pd.Timestamp(b.day) for b in rows]),
            dtype="float64",
        ).sort_index()
        for symbol, rows in grouped.items()
    }


class PricePanel:
    def __init__(self, closes: dict[str, FloatSeries]) -> None:
        self._closes = closes
        self._models: dict[str, SymbolModel] = {}

    def has(self, symbol: str) -> bool:
        return symbol in self._closes and not self._closes[symbol].empty

    def close(self, symbol: str) -> FloatSeries:
        if not self.has(symbol):
            raise InsufficientHistoryError(f"no prices stored for {symbol}")
        return self._closes[symbol]

    def calendar(self, calendar: Calendar) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(self.close(MARKET_SYMBOLS[calendar]).index)

    def returns(self, symbol: str, calendar: Calendar) -> FloatSeries:
        return log_returns(self.close(symbol), self.calendar(calendar))

    def market(self, calendar: Calendar) -> FloatSeries:
        return self.returns(MARKET_SYMBOLS[calendar], calendar)

    @cached_property
    def theme(self) -> FloatSeries:
        soxx = self.returns(THEME_SYMBOL, Calendar.US)
        spy = self.market(Calendar.US)
        return abnormal(soxx, spy, rolling_slope(soxx, spy))

    @cached_property
    def spy(self) -> FloatSeries:
        return self.market(Calendar.US)

    def theme_on(self, calendar: Calendar) -> FloatSeries:
        if calendar == Calendar.US:
            return self.theme
        return pair_with_previous(self.theme, self.calendar(calendar))

    def model(self, symbol: str, calendar: Calendar) -> SymbolModel:
        key = f"{symbol}|{calendar.value}"
        if key not in self._models:
            self._models[key] = self._fit(symbol, calendar, self.market(calendar))
        return self._models[key]

    def us_market_model(self, symbol: str, calendar: Calendar) -> SymbolModel:
        if calendar == Calendar.US:
            return self.model(symbol, calendar)
        key = f"{symbol}|{calendar.value}|spy"
        if key not in self._models:
            spy = pair_with_previous(self.spy, self.calendar(calendar))
            self._models[key] = self._fit(symbol, calendar, spy)
        return self._models[key]

    def _fit(self, symbol: str, calendar: Calendar, market: FloatSeries) -> SymbolModel:
        r = self.returns(symbol, calendar)
        beta_market = rolling_slope(r, market)
        ar = abnormal(r, market, beta_market)
        theta = self.theme_on(calendar)
        beta_theme = rolling_slope(ar, theta)
        return SymbolModel(
            symbol=symbol,
            calendar=calendar,
            r=r,
            ar=ar,
            beta_market=beta_market,
            theta=theta,
            beta_theme=beta_theme,
            resid=ar - beta_theme * theta,
        )
