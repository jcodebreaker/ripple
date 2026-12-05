import math

import pandas as pd

from ripple_contracts.enums import IvSource
from ripple_contracts.models import Entity, MarketState
from ripple_data.errors import InsufficientHistoryError
from ripple_data.market.factors import PricePanel
from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import annualise, ewma_std

PRICE_SOURCE = "yfinance_prototype"


def _last_valid(series: FloatSeries, label: str) -> float:
    valid = series.dropna()
    if valid.empty:
        raise InsufficientHistoryError(f"no estimate of {label}")
    return float(valid.iloc[-1])


def compute_market_state(panel: PricePanel, entity: Entity, mcap_usd: float | None) -> MarketState:
    model = panel.model(entity.yf_symbol, entity.calendar)
    closes = panel.close(entity.yf_symbol).reindex(panel.calendar(entity.calendar)).dropna()
    if closes.empty:
        raise InsufficientHistoryError(f"no closes for {entity.yf_symbol}")
    vol_annual = annualise(_last_valid(ewma_std(model.r), "volatility"))
    idio = _last_valid(ewma_std(model.resid), "idiosyncratic volatility")
    if math.isnan(vol_annual) or vol_annual <= 0:
        raise InsufficientHistoryError(f"volatility of {entity.yf_symbol} is not positive")
    return MarketState(
        entity_id=entity.entity_id,
        as_of=pd.Timestamp(closes.index[-1]).date(),
        last_close=float(closes.iloc[-1]),
        mcap_usd=mcap_usd,
        vol_ewma_annual=vol_annual,
        idio_vol_daily=idio,
        beta_market=_last_valid(model.beta_market, "market beta"),
        beta_theme=_last_valid(model.beta_theme, "theme beta"),
        implied_vol_annual=vol_annual,
        iv_source=IvSource.PROXY_EWMA_REALISED,
        price_source=PRICE_SOURCE,
    )


def theme_vol_daily(panel: PricePanel) -> float:
    return _last_valid(ewma_std(panel.theme), "theme volatility")
