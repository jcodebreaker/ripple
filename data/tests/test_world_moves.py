from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from ripple_contracts.models import Bar
from ripple_contracts.world import (
    CHANNEL_YARDSTICKS,
    HORIZON_SESSIONS,
    MARKET_SYMBOL,
    AnalogueEvent,
    Channel,
    EventLibrary,
    Horizon,
    preferred_priors,
)
from ripple_data.world import MappingPrices, WorldPanel, build_tables
from ripple_data.world.moves import (
    BIG_NEWS_SIGMAS,
    LOOKBACK,
    MIN_LOOKBACK,
    WINDOW,
    channel_moves,
    channel_priors,
)
from ripple_data.world.prices import world_complete_bars
from ripple_data.world.sessions import late_close
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_library
from ripple_testing.world_fixture import channel_moves as reference_moves
from ripple_testing.world_fixture import channel_priors as reference_priors
from ripple_testing.world_fixture import fixture_panel
from ripple_testing.world_prices import LEVEL_SYMBOLS, START_LEVEL, START_PRICE

UNFINISHED = "jade_channel_conflict_2024_08"


def _prices(cut: date | None = None) -> MappingPrices:
    panel = fixture_panel()
    prices = MappingPrices.from_arrays(panel.sessions, panel.closes)
    if cut is None:
        return prices
    stamp = pd.Timestamp(cut)
    return MappingPrices(
        {s: c[c.index <= stamp] for s in panel.closes if (c := prices.closes(s)) is not None}
    )


def _with_origin() -> MappingPrices:
    panel = fixture_panel()
    origin = panel.sessions[0] - timedelta(days=3)
    closes = {
        s: np.concatenate(([START_LEVEL if s in LEVEL_SYMBOLS else START_PRICE], c))
        for s, c in panel.closes.items()
    }
    return MappingPrices.from_arrays((origin, *panel.sessions), closes)


def _without(event: AnalogueEvent, symbols: set[str]) -> AnalogueEvent:
    kept = [s for s in event.yardsticks_available if s not in symbols]
    return event.model_copy(update={"yardsticks_available": kept})


def test_as_of_cut_drops_unfinished_windows_and_ignores_later_prices() -> None:
    panel = fixture_panel()
    as_of = panel.sessions[panel.position(date(2024, 8, 21)) + 10]
    catalogue, library = fake_catalogue(), fake_library()
    full = build_tables(_prices(), catalogue, library, as_of)
    cut = build_tables(_prices(as_of), catalogue, library, as_of)
    assert full == cut
    assert full.last_session == as_of
    moved = {m.event_id for m in full.channel_moves}
    recorded = {e.event_id for r in full.records for e in r.entries}
    finished = {e.event_id for e in library.events} - {UNFINISHED}
    assert moved == finished
    assert recorded == finished
    ends = [m.end_session for m in full.channel_moves]
    ends += [e.end_session for r in full.records for e in r.entries]
    ends += [s.window_end for s in full.sensitivities]
    assert max(ends) <= as_of
    assert {p.channel for p in full.preferred_priors()} == set(Channel)


def test_fallback_uses_the_next_yardstick_and_never_a_proxy() -> None:
    library = fake_library()
    amber, cobalt = library.events[0], library.events[1]
    events = [_without(amber, {"BZ=F"}), _without(cobalt, {"BZ=F", "CL=F"}), *library.events[2:]]
    changed = EventLibrary(library_version=library.library_version, events=events)
    world = WorldPanel(_prices(), FAKE_AS_OF)
    moves = {(m.event_id, m.channel): m for m in channel_moves(world, changed)}
    assert moves[(amber.event_id, Channel.OIL)].symbol == "CL=F"
    assert (cobalt.event_id, Channel.OIL) not in moves
    assert moves[(library.events[2].event_id, Channel.OIL)].symbol == "BZ=F"
    assert (amber.event_id, Channel.SHIPPING) not in moves
    listed = {e.event_id: e.yardsticks_available for e in events}
    assert all(m.symbol in listed[m.event_id] for m in moves.values())


def test_moves_and_swings_match_the_contract_reference_units() -> None:
    panel = fixture_panel()
    world = WorldPanel(_prices(), FAKE_AS_OF)
    mine = {(m.event_id, m.channel): m for m in channel_moves(world, fake_library())}
    reference = {(m.event_id, m.channel): m for m in reference_moves(panel, fake_library())}
    assert mine.keys() == reference.keys()
    for key, move in reference.items():
        assert mine[key].symbol == move.symbol
        assert mine[key].end_session == move.end_session
        for horizon in Horizon:
            assert mine[key].move.at(horizon) == pytest.approx(
                move.move.at(horizon), rel=1e-8, abs=1e-9
            )
    priors = preferred_priors(channel_priors(world))
    checked = 0
    for prior in reference_priors(panel, FAKE_AS_OF):
        assert priors[prior.channel].symbol == prior.symbol
        if late_close(prior.symbol):
            continue
        for horizon in Horizon:
            assert priors[prior.channel].swing.at(horizon) == pytest.approx(
                prior.swing.at(horizon), rel=1e-8, abs=1e-9
            )
        checked += 1
    assert checked >= 8


def test_news_mean_and_spread_match_an_independent_reference() -> None:
    panel = fixture_panel()
    world = WorldPanel(_with_origin(), FAKE_AS_OF)
    priors = preferred_priors(channel_priors(world))
    market = panel.changes(MARKET_SYMBOL)
    starts = [
        t
        for t in range(MIN_LOOKBACK, len(market) - WINDOW + 1)
        if abs(market[t]) >= BIG_NEWS_SIGMAS * float(np.std(market[max(0, t - LOOKBACK) : t]))
    ]
    for channel in (Channel.OIL, Channel.EQUITY_RISK, Channel.RATES, Channel.CHIPS):
        symbol = CHANNEL_YARDSTICKS[channel][0]
        moves: dict[Horizon, list[float]] = {h: [] for h in Horizon}
        for t in starts:
            before = panel.sessions[t - 1]
            series = panel.orthogonal(symbol, before, LOOKBACK)
            for h, n in HORIZON_SESSIONS.items():
                swing = panel.swing(series, before, n, LOOKBACK)
                moves[h].append(panel.window_sum(series, panel.sessions[t], n) / swing)
        prior = priors[channel]
        assert prior.n_days == len(starts)
        for h in Horizon:
            assert prior.news_mean.at(h) == pytest.approx(float(np.mean(moves[h])), rel=1e-9)
            assert prior.news_sd.at(h) == pytest.approx(float(np.std(moves[h], ddof=1)), rel=1e-9)


def test_late_closing_symbols_skip_the_as_of_bar_and_partial_bars() -> None:
    world = WorldPanel(_prices(), FAKE_AS_OF)
    brent, market = world.closes("BZ=F"), world.closes(MARKET_SYMBOL)
    assert brent is not None
    assert market is not None
    assert brent.index[-1].date() < FAKE_AS_OF == market.index[-1].date()
    day = FAKE_AS_OF
    bars = [
        Bar(symbol=s, day=day, close=1.0, adj_close=1.0, volume=0.0)
        for s in ("BZ=F", "DX-Y.NYB", MARKET_SYMBOL)
    ]
    early = datetime(2026, 12, 4, 22, 0, tzinfo=UTC)
    late = datetime(2026, 12, 4, 22, 45, tzinfo=UTC)
    assert [b.symbol for b in world_complete_bars(bars, early)] == [MARKET_SYMBOL]
    assert len(world_complete_bars(bars, late)) == 3
