import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import structlog
import yfinance as yf
from yfinance.exceptions import YFException

from ripple_contracts.enums import IvSource
from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Bar, ImpliedVol
from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import annualise, ewma_std

SOURCE_NAME = "yfinance_prototype"
FX_SYMBOLS = {"KRW": "KRW=X", "TWD": "TWD=X", "JPY": "JPY=X"}
FX_LOOKBACK_DAYS = 14
IV_LOOKBACK_DAYS = 400
SOURCE_ERRORS = (OSError, KeyError, ValueError, TypeError, AttributeError, YFException)

type Download = Callable[..., pd.DataFrame | None]
type QuoteInfo = Callable[[str], dict[str, Any]]

log = structlog.get_logger("ripple_data.yfinance")


def fast_info(symbol: str) -> dict[str, Any]:
    info = yf.Ticker(symbol).fast_info
    return {"market_cap": info["marketCap"], "currency": info["currency"]}


def _volume(frame: pd.DataFrame, symbol: str) -> FloatSeries:
    if ("Volume", symbol) in frame.columns:
        return frame[("Volume", symbol)].fillna(0.0)
    return pd.Series(0.0, index=frame.index)


def parse_frame(frame: pd.DataFrame | None, symbols: list[str]) -> list[Bar]:
    if frame is None or frame.empty:
        return []
    if not isinstance(frame.columns, pd.MultiIndex):
        raise ExternalSourceError("yfinance returned an unexpected column layout")
    bars: list[Bar] = []
    for symbol in symbols:
        if ("Close", symbol) not in frame.columns:
            continue
        closes = frame[("Close", symbol)].dropna()
        volumes = _volume(frame, symbol)
        stamps = pd.DatetimeIndex(closes.index)
        bars.extend(
            Bar(
                symbol=symbol,
                day=stamp.date(),
                close=float(value),
                adj_close=float(value),
                volume=float(volumes.get(stamp, 0.0)),
            )
            for stamp, value in zip(stamps, closes.to_numpy(), strict=True)
            if float(value) > 0
        )
    return bars


class YFinanceSource:
    name = SOURCE_NAME

    def __init__(self, download: Download | None = None, quote: QuoteInfo | None = None) -> None:
        self._download: Download = download or yf.download
        self._quote: QuoteInfo = quote or fast_info
        self._fx: dict[str, float] = {}

    def daily_bars(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        try:
            frame = self._download(
                tickers=symbols,
                start=start.isoformat(),
                end=(end + timedelta(days=1)).isoformat(),
                auto_adjust=True,
                actions=False,
                progress=False,
                threads=True,
                group_by="column",
                multi_level_index=True,
            )
        except SOURCE_ERRORS as error:
            raise ExternalSourceError(f"yfinance download failed: {error}") from error
        bars = parse_frame(frame, symbols)
        log.info("yfinance_bars", symbols=len(symbols), bars=len(bars))
        return bars

    def implied_vol(self, symbol: str, as_of: date) -> ImpliedVol:
        bars = self.daily_bars([symbol], as_of - timedelta(days=IV_LOOKBACK_DAYS), as_of)
        closes = pd.Series([b.adj_close for b in bars], dtype="float64")
        returns = pd.Series(np.log(closes / closes.shift(1)), dtype="float64").dropna()
        if returns.empty:
            raise ExternalSourceError(f"no price history for {symbol}")
        value = annualise(float(ewma_std(returns).iloc[-1]))
        return ImpliedVol(
            symbol=symbol, as_of=as_of, value_annual=value, source=IvSource.PROXY_EWMA_REALISED
        )

    def market_cap_usd(self, symbol: str) -> float | None:
        try:
            info = self._quote(symbol)
            value = float(info["market_cap"])
            currency = str(info["currency"]).upper()
        except SOURCE_ERRORS as error:
            log.warning("market_cap_unavailable", symbol=symbol, reason=str(error))
            return None
        if math.isnan(value) or value <= 0:
            return None
        if currency == "USD":
            return value
        rate = self._fx_rate(currency)
        return value / rate if rate else None

    def _fx_rate(self, currency: str) -> float | None:
        if currency not in FX_SYMBOLS:
            log.warning("market_cap_currency_unsupported", currency=currency)
            return None
        if currency not in self._fx:
            today = date.today()
            pair = FX_SYMBOLS[currency]
            bars = self.daily_bars([pair], today - timedelta(days=FX_LOOKBACK_DAYS), today)
            if not bars:
                return None
            self._fx[currency] = bars[-1].adj_close
        return self._fx[currency]
