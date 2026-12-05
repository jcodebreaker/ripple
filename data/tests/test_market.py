import math
from datetime import date

import pandas as pd
import pytest

from ripple_contracts.enums import (
    Calendar,
    EventSeries,
    EventWindow,
    IvSource,
    RoleClass,
    ShockClass,
)
from ripple_contracts.models import Bar, Entity, EventRecord
from ripple_data.errors import InsufficientHistoryError
from ripple_data.market.factors import PricePanel, calendar_for_symbol, closes_from_bars
from ripple_data.market.reactions import compute_reactions, window_reactions
from ripple_data.market.state import compute_market_state, theme_vol_daily


def _entity(symbol: str, calendar: Calendar = Calendar.US) -> Entity:
    return Entity(
        entity_id=symbol.lower(),
        name=symbol,
        short_name=symbol,
        ticker=symbol,
        yf_symbol=symbol,
        country="US",
        calendar=calendar,
        currency="USD",
        role="test",
        role_class=RoleClass.COMPONENTS,
        is_hub=False,
    )


def _event(symbol: str, day: date) -> EventRecord:
    return EventRecord(
        event_id="evt_test",
        shock_class=ShockClass.KEY_PERSON_DEPARTURE,
        entity_id=None,
        yf_symbol=symbol,
        name="test",
        event_date=day,
        features={"onset": "sudden", "successor": "insider", "founder": "no"},
        source_url="https://www.sec.gov/x.htm",
        quote="A quote long enough for the test.",
    )


def test_calendars_from_symbols() -> None:
    assert calendar_for_symbol("2330.TW") == Calendar.TW
    assert calendar_for_symbol("005930.KS") == Calendar.KR
    assert calendar_for_symbol("8035.T") == Calendar.JP
    assert calendar_for_symbol("NVDA") == Calendar.US
    assert calendar_for_symbol("^TWII") == Calendar.TW
    assert calendar_for_symbol("^KS11") == Calendar.KR
    assert calendar_for_symbol("^N225") == Calendar.JP
    assert calendar_for_symbol("SPY") == Calendar.US


def test_closes_from_bars_groups_by_symbol() -> None:
    bars = [
        Bar(symbol="A", day=date(2024, 1, 3), close=2, adj_close=2, volume=1),
        Bar(symbol="A", day=date(2024, 1, 2), close=1, adj_close=1, volume=1),
        Bar(symbol="B", day=date(2024, 1, 2), close=5, adj_close=5, volume=1),
    ]
    closes = closes_from_bars(bars)
    assert list(closes["A"]) == [1.0, 2.0]
    assert list(closes["B"]) == [5.0]


def test_market_model_recovers_betas(panel: PricePanel) -> None:
    high = panel.model("AAA", Calendar.US)
    low = panel.model("BBB", Calendar.US)
    assert high.beta_market.dropna().iloc[-1] == pytest.approx(1.5, abs=0.15)
    assert low.beta_market.dropna().iloc[-1] == pytest.approx(0.5, abs=0.15)
    assert panel.model("AAA", Calendar.US) is high
    taiwan = panel.model("2330.TW", Calendar.TW)
    assert taiwan.theta.notna().sum() > 400


def test_market_state_from_prices(panel: PricePanel) -> None:
    state = compute_market_state(panel, _entity("AAA"), 1e9)
    assert state.iv_source == IvSource.PROXY_EWMA_REALISED
    assert state.implied_vol_annual == state.vol_ewma_annual
    assert state.vol_ewma_annual > 0
    assert state.beta_market == pytest.approx(1.5, abs=0.2)
    assert theme_vol_daily(panel) > 0
    with pytest.raises(InsufficientHistoryError):
        compute_market_state(panel, _entity("MISSING"), None)


def test_market_state_needs_enough_history() -> None:
    short = PricePanel(
        {
            "SPY": pd.Series([1.0, 1.1, 1.2], index=pd.bdate_range("2024-01-01", periods=3)),
            "AAA": pd.Series([1.0, 1.1, 1.0], index=pd.bdate_range("2024-01-01", periods=3)),
        }
    )
    with pytest.raises(InsufficientHistoryError):
        compute_market_state(short, _entity("AAA"), None)


def test_event_reactions_cover_firm_and_theme(panel: PricePanel) -> None:
    reactions = compute_reactions(panel, _event("AAA", date(2022, 6, 4)))
    assert [(r.series, r.window) for r in reactions] == [
        (EventSeries.FIRM, EventWindow.REACTION_1),
        (EventSeries.FIRM, EventWindow.DRIFT_2_21),
        (EventSeries.THEME, EventWindow.REACTION_1),
        (EventSeries.THEME, EventWindow.DRIFT_2_21),
    ]
    first = reactions[0]
    assert first.z == pytest.approx(first.car_pct / 100 / first.sigma_daily)
    assert compute_reactions(panel, _event("AAA", date(2021, 2, 1))) == []
    assert compute_reactions(panel, _event("NOPE", date(2022, 6, 4))) == []


def test_window_reactions_reject_incomplete_windows(panel: PricePanel) -> None:
    ar = panel.model("AAA", Calendar.US).ar
    with pytest.raises(InsufficientHistoryError):
        window_reactions(ar, date(2030, 1, 1), EventSeries.FIRM)
    last = pd.Timestamp(ar.index[-5]).date()
    with pytest.raises(InsufficientHistoryError):
        window_reactions(ar, last, EventSeries.FIRM)
    assert not math.isnan(window_reactions(ar, date(2022, 6, 6), EventSeries.FIRM)[0].z)
