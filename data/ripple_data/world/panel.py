from datetime import date
from typing import Protocol

import numpy as np
import numpy.typing as npt
import pandas as pd

from ripple_contracts.enums import Calendar
from ripple_contracts.world import CHANNEL_UNIT, MARKET_SYMBOL, YARDSTICK_CHANNEL, ChannelUnit
from ripple_data.market.factors import calendar_for_symbol
from ripple_data.market.frames import FloatSeries
from ripple_data.world.sessions import late_close

type Floats = npt.NDArray[np.float64]

FILL_LIMIT = 5
YIELD_SYMBOLS = frozenset(
    s for s, c in YARDSTICK_CHANNEL.items() if CHANNEL_UNIT[c] is ChannelUnit.YIELD_CHANGE
)


class WorldPrices(Protocol):
    def closes(self, symbol: str) -> FloatSeries | None: ...


class WorldPanel:
    def __init__(self, prices: WorldPrices, as_of: date) -> None:
        self.as_of = as_of
        self._prices = prices
        self._closes: dict[str, FloatSeries | None] = {}
        self._returns: dict[str, Floats] = {}

    def closes(self, symbol: str) -> FloatSeries | None:
        if symbol not in self._closes:
            raw = self._prices.closes(symbol)
            cut: FloatSeries | None = None
            if raw is not None:
                valid = raw.notna() if symbol in YIELD_SYMBOLS else raw > 0
                stamp = pd.Timestamp(self.as_of)
                before = raw.index < stamp if late_close(symbol) else raw.index <= stamp
                kept = raw[before & valid].sort_index()
                cut = kept if not kept.empty else None
            self._closes[symbol] = cut
        return self._closes[symbol]

    def has(self, symbol: str) -> bool:
        return self.closes(symbol) is not None

    @property
    def us_sessions(self) -> pd.DatetimeIndex:
        market = self.closes(MARKET_SYMBOL)
        return pd.DatetimeIndex([]) if market is None else pd.DatetimeIndex(market.index)

    def last_session(self) -> date | None:
        sessions = self.us_sessions
        return None if len(sessions) == 0 else pd.Timestamp(sessions[-1]).date()

    def is_us(self, symbol: str) -> bool:
        return calendar_for_symbol(symbol) is Calendar.US

    def sessions_of(self, symbol: str) -> pd.DatetimeIndex:
        if self.is_us(symbol):
            return self.us_sessions
        own = self.closes(symbol)
        return pd.DatetimeIndex([]) if own is None else pd.DatetimeIndex(own.index)

    def returns(self, symbol: str) -> Floats:
        if symbol not in self._returns:
            sessions = self.sessions_of(symbol)
            closes = self.closes(symbol)
            if closes is None:
                values: Floats = np.full(len(sessions), np.nan, dtype=np.float64)
            else:
                both = sessions.union(pd.DatetimeIndex(closes.index))
                union = closes.reindex(both).ffill(limit=FILL_LIMIT)
                level = union.reindex(sessions).to_numpy(dtype=np.float64)
                previous = np.concatenate(([np.nan], level[:-1]))
                change = level - previous if symbol in YIELD_SYMBOLS else np.log(level / previous)
                values = np.asarray(change, dtype=np.float64)
            self._returns[symbol] = values
        return self._returns[symbol]


def start_position(sessions: pd.DatetimeIndex, day: date) -> int:
    return int(sessions.searchsorted(pd.Timestamp(day), side="left"))


def session_day(sessions: pd.DatetimeIndex, position: int) -> date:
    return pd.Timestamp(sessions[position]).date()
