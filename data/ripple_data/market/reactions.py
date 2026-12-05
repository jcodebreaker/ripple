import math
from datetime import date

import numpy as np
import pandas as pd
import structlog

from ripple_contracts.enums import Calendar, EventSeries, EventWindow
from ripple_contracts.models import EventReaction, EventRecord
from ripple_data.errors import InsufficientHistoryError
from ripple_data.market.factors import PricePanel, calendar_for_symbol
from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import MIN_OBS, ewma_std

DRIFT_SESSIONS = 20
MIN_DRIFT_OBS = 15

log = structlog.get_logger("ripple_data.events")


def _first_session(index: pd.DatetimeIndex, day: date) -> int:
    position = int(index.searchsorted(pd.Timestamp(day), side="left"))
    if position >= len(index):
        raise InsufficientHistoryError(f"no session on or after {day}")
    return position


def window_reactions(series: FloatSeries, day: date, kind: EventSeries) -> list[EventReaction]:
    index = pd.DatetimeIndex(series.index)
    position = _first_session(index, day)
    history = series.iloc[:position]
    if int(history.notna().sum()) < MIN_OBS:
        raise InsufficientHistoryError(f"fewer than {MIN_OBS} observations before {day}")
    sigma = float(ewma_std(history).iloc[-1])
    first = float(series.iloc[position])
    drift_values = series.iloc[position + 1 : position + 1 + DRIFT_SESSIONS].to_numpy(np.float64)
    observed = drift_values[~np.isnan(drift_values)]
    if math.isnan(first) or observed.size < MIN_DRIFT_OBS or not sigma > 0:
        raise InsufficientHistoryError(f"event window around {day} is incomplete")
    drift = float(observed.sum())
    return [
        _reaction(EventWindow.REACTION_1, kind, first, sigma, 1),
        _reaction(EventWindow.DRIFT_2_21, kind, drift, sigma, int(observed.size)),
    ]


def _reaction(
    window: EventWindow, kind: EventSeries, car: float, sigma: float, horizon: int
) -> EventReaction:
    return EventReaction(
        window=window,
        series=kind,
        car_pct=car * 100.0,
        z=car / (sigma * math.sqrt(horizon)),
        sigma_daily=sigma,
    )


def compute_reactions(
    panel: PricePanel, event: EventRecord, calendar: Calendar | None = None
) -> list[EventReaction]:
    chosen = calendar or calendar_for_symbol(event.yf_symbol)
    try:
        firm = panel.model(event.yf_symbol, chosen).ar
        reactions = window_reactions(firm, event.event_date, EventSeries.FIRM)
        reactions += window_reactions(panel.theme, event.event_date, EventSeries.THEME)
    except InsufficientHistoryError as error:
        log.warning("event_reactions_skipped", event_id=event.event_id, reason=str(error))
        return []
    return reactions
