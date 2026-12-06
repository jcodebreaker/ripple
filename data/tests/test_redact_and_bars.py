from datetime import UTC, date, datetime

from ripple_contracts.enums import Calendar
from ripple_contracts.models import Bar
from ripple_data.market.prices import complete_bars, last_complete_day


def _bar(symbol: str, day: date) -> Bar:
    return Bar(symbol=symbol, day=day, close=1.0, adj_close=1.0, volume=1.0)


def test_last_complete_day_waits_for_the_close_to_settle() -> None:
    before = datetime(2026, 12, 3, 21, 10, tzinfo=UTC)
    after = datetime(2026, 12, 3, 21, 40, tzinfo=UTC)
    assert last_complete_day(Calendar.US, before) == date(2026, 12, 2)
    assert last_complete_day(Calendar.US, after) == date(2026, 12, 3)
    assert last_complete_day(Calendar.TW, after) == date(2026, 12, 3)
    assert last_complete_day(Calendar.JP, datetime(2026, 12, 4, 6, 30, tzinfo=UTC)) == date(
        2026, 12, 3
    )


def test_in_progress_bars_are_dropped() -> None:
    now = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
    bars = [
        _bar("NVDA", date(2026, 12, 2)),
        _bar("NVDA", date(2026, 12, 3)),
        _bar("2330.TW", date(2026, 12, 3)),
    ]
    kept = complete_bars(bars, now)
    assert [(b.symbol, b.day) for b in kept] == [
        ("NVDA", date(2026, 12, 2)),
        ("2330.TW", date(2026, 12, 3)),
    ]
