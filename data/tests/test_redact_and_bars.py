from datetime import UTC, date, datetime

from ripple_contracts.enums import Calendar
from ripple_contracts.models import Bar
from ripple_data.market.prices import complete_bars, last_complete_day
from ripple_data.seeding.redact import REDACTED, personal_data, redact


def test_emails_and_phones_are_redacted() -> None:
    text = (
        "Write to someone.name@example.co.uk or call +1 408 555 0100, (408) 555-0199, "
        "408-555-0123 ext. 42."
    )
    cleaned = redact(text)
    assert personal_data(cleaned) == []
    assert "example.co.uk" not in cleaned
    assert cleaned.count(REDACTED) >= 4


def test_numbers_that_are_not_phones_survive() -> None:
    text = "Revenue was $1,234.5 million on 2024-01-18, up 12.3-14.5% across 10-K items 1-1A."
    assert redact(text) == text
    assert personal_data(text) == []


def test_contact_block_names_are_stripped() -> None:
    text = "\n".join(
        [
            "Results were strong.",
            "",
            "Media Contact: Pat Example",
            "Example Corp",
            "+1 650 555 0101",
            "pat@example.com",
            "",
            "A long closing paragraph that has nothing to do with the contact block at all.",
        ]
    )
    lines = redact(text).split("\n")
    assert lines[2] == f"Media Contact: {REDACTED}"
    assert lines[3:6] == [REDACTED] * 3
    assert lines[0] == "Results were strong."
    assert lines[-1].startswith("A long closing paragraph")


def test_heading_without_contact_lines_is_left_alone() -> None:
    text = "Investor Relations: see the website\nNothing personal here."
    assert redact(text) == text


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
