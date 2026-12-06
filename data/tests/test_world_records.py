from datetime import date

import numpy as np
import pandas as pd
import pytest

from ripple_contracts.world import (
    AnalogueEvent,
    CatalogueKind,
    CatalogueRow,
    Channel,
    Depth,
    EventLibrary,
    EventType,
    Horizon,
    Ring,
)
from ripple_data.world import MappingPrices, WorldPanel
from ripple_data.world.records import MARKET_ID, entity_record, entity_records
from ripple_testing.world_fakes import (
    FAKE_AS_OF,
    PANEL_START,
    fake_catalogue,
    fake_library,
    fake_planted,
)
from ripple_testing.world_fixture import entity_record as reference_record
from ripple_testing.world_fixture import fixture_panel
from ripple_testing.world_prices import business_days, synthetic_panel


def test_records_match_the_contract_reference_for_every_row() -> None:
    panel = fixture_panel()
    catalogue, library = fake_catalogue(), fake_library()
    prices = MappingPrices.from_arrays(panel.sessions, panel.closes)
    records = entity_records(WorldPanel(prices, FAKE_AS_OF), catalogue, library)
    assert [r.target_id for r in records] == [r.target_id for r in catalogue.rows]
    for record in records:
        row = catalogue.row(record.target_id)
        reference = reference_record(panel, row, library)
        plain = row.ring is Ring.MARKET or row.yardstick_for is Channel.RATES
        assert (record.market_id is None) == plain
        assert record.market_id == reference.market_id
        assert [e.event_id for e in record.entries] == [e.event_id for e in reference.entries]
        for mine, theirs in zip(record.entries, reference.entries, strict=True):
            assert mine.end_session == theirs.end_session
            for h in Horizon:
                assert mine.move.at(h) == pytest.approx(theirs.move.at(h), rel=1e-9, abs=1e-12)
    rates = next(r for r in records if r.target_id == "yd_us10y")
    expected = panel.window_sum(panel.changes("^TNX"), library.events[0].first_session, 5)
    assert rates.entries[0].move.h5 == pytest.approx(expected, rel=1e-9)


def test_records_equal_the_planted_paths_relative_to_the_market() -> None:
    planted = fake_planted()
    panel = synthetic_panel(planted, business_days(PANEL_START, FAKE_AS_OF), seed=3, noise=0.0)
    catalogue = fake_catalogue()
    prices = MappingPrices.from_arrays(panel.sessions, panel.closes)
    records = entity_records(WorldPanel(prices, FAKE_AS_OF), catalogue, fake_library())
    by_symbol = {catalogue.row(r.target_id).symbol: r for r in records}
    events = {e.event_id: e for e in planted.events}
    for symbol, exposures in planted.exposures.items():
        record = by_symbol[symbol]
        ring0 = catalogue.row(record.target_id).ring is Ring.MARKET
        assert [e.event_id for e in record.entries] == sorted(events)
        for entry in record.entries:
            event = events[entry.event_id]
            for k, horizon in enumerate(Horizon):
                paths = {c: p[k] for c, p in event.channel_paths.items()}
                market = paths.get(Channel.EQUITY_RISK, 0.0)
                own = sum(b * paths.get(c, 0.0) for c, b in exposures.items())
                extra = event.target_extras.get(symbol, 0.0)
                expected = own + extra - (0.0 if ring0 else market)
                assert entry.move.at(horizon) == pytest.approx(expected, abs=1e-12)


def test_a_foreign_name_is_measured_against_the_sp500_on_paired_sessions() -> None:
    us_days = pd.bdate_range("2024-01-01", "2024-12-31")
    market = np.random.default_rng(5).normal(0.0, 0.01, len(us_days))
    local_days = us_days[1:].delete([30, 31, 95])
    first = date(2024, 6, 3)
    extra = 0.04
    local = []
    for day in local_days:
        j = int(us_days.searchsorted(day)) - 1
        local.append(market[j] + (extra if day == pd.Timestamp("2024-06-04") else 0.0))
    prices = MappingPrices(
        {
            "^GSPC": pd.Series(100 * np.exp(np.cumsum(market)), index=us_days),
            "9999.TW": pd.Series(50 * np.exp(np.cumsum(local)), index=local_days),
        }
    )
    row = CatalogueRow(
        target_id="stk_9999.tw",
        symbol="9999.TW",
        name="Invented Taiwan Works",
        ring=Ring.STOCKS,
        kind=CatalogueKind.STOCK,
        depth=Depth.DEEP,
    )
    event = AnalogueEvent(
        event_id="invented_event_2024_06",
        name="Invented event",
        event_type=EventType.TARIFF,
        features={"level": "high", "breadth": "broad", "partners": "all", "retaliation": "none"},
        first_session=first,
        source_url="https://example.org/invented",
        publisher="Example",
        quote="An invented quote.",
        yardsticks_available=["^GSPC"],
    )
    library = EventLibrary(library_version="invented-1", events=[event])
    record = entity_record(WorldPanel(prices, date(2024, 12, 31)), row, library)
    assert record.market_id == MARKET_ID
    entry = record.entries[0]
    assert entry.end_session > first
    for h in Horizon:
        assert entry.move.at(h) == pytest.approx(extra, abs=1e-12)
