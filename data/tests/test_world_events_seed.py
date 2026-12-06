import json
import re
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import pytest

EVENTS_FILE = Path(__file__).resolve().parents[2] / "data" / "seed" / "world" / "events.json"

FEATURES: dict[str, dict[str, frozenset[str]]] = {
    "armed_conflict": {
        "intensity": frozenset({"limited", "sustained", "wide"}),
        "duration": frozenset({"days", "weeks", "months"}),
        "chokepoint": frozenset({"none", "threatened", "closed"}),
        "us_role": frozenset({"none", "support", "direct"}),
    },
    "strike_or_attack": {
        "target": frozenset({"military", "energy", "infrastructure", "civilian"}),
        "retaliation": frozenset({"none", "limited", "broad"}),
        "chokepoint": frozenset({"none", "threatened", "closed"}),
        "us_role": frozenset({"none", "support", "direct"}),
    },
    "sanctions": {
        "breadth": frozenset({"targeted", "sectoral", "broad"}),
        "energy": frozenset({"excluded", "partial", "included"}),
        "coalition": frozenset({"single", "partial", "broad"}),
    },
    "export_control": {
        "products": frozenset({"chips", "chip_tools", "broad_tech"}),
        "breadth": frozenset({"named_firms", "country_wide"}),
        "retaliation": frozenset({"none", "limited", "broad"}),
    },
    "tariff": {
        "level": frozenset({"low", "medium", "high"}),
        "breadth": frozenset({"narrow", "sectoral", "broad"}),
        "partners": frozenset({"one", "several", "all"}),
        "retaliation": frozenset({"none", "limited", "broad"}),
    },
    "chokepoint_disruption": {
        "severity": frozenset({"threatened", "partial", "closed"}),
        "duration": frozenset({"days", "weeks", "months"}),
        "cargo": frozenset({"oil", "gas", "containers", "mixed"}),
    },
    "energy_supply_shock": {
        "commodity": frozenset({"oil", "gas", "both"}),
        "size": frozenset({"small", "medium", "large"}),
        "duration": frozenset({"days", "weeks", "months"}),
    },
    "financial_stress": {
        "origin": frozenset({"banks", "sovereign", "markets"}),
        "spread": frozenset({"contained", "regional", "global"}),
        "response": frozenset({"fast", "slow"}),
    },
    "political_transition": {
        "kind": frozenset({"election", "leadership_change", "unrest"}),
        "policy_shift": frozenset({"small", "medium", "large"}),
    },
    "health_or_disaster": {
        "kind": frozenset({"pandemic", "earthquake", "storm", "other"}),
        "reach": frozenset({"local", "regional", "global"}),
        "duration": frozenset({"days", "weeks", "months"}),
    },
}

YARDSTICKS = frozenset(
    {
        "BZ=F",
        "CL=F",
        "NG=F",
        "GC=F",
        "^TNX",
        "DX-Y.NYB",
        "BDRY",
        "ZW=F",
        "^GSPC",
        "^VIX",
        "HYG",
        "ITA",
        "SOXX",
        "FXI",
        "EEM",
        "HG=F",
    }
)

FIELDS = frozenset(
    {
        "event_id",
        "name",
        "event_type",
        "features",
        "first_session",
        "source_url",
        "publisher",
        "quote",
        "yardsticks_available",
    }
)

UNSCHEDULED_CLOSURES = frozenset(
    date.fromisoformat(day)
    for day in (
        "2001-09-11",
        "2001-09-12",
        "2001-09-13",
        "2001-09-14",
        "2004-06-11",
        "2007-01-02",
        "2012-10-29",
        "2012-10-30",
        "2018-12-05",
        "2025-01-09",
    )
)

ID_PATTERN = re.compile(r"[a-z0-9_.-]+")


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _nyse_holidays(year: int) -> frozenset[date]:
    days = {
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _easter(year) - timedelta(days=2),
        _last_weekday(year, 5, 0),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
    }
    if date(year, 1, 1).weekday() != 5:
        days.add(_observed(date(year, 1, 1)))
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))
    return frozenset(days)


def _is_session(day: date) -> bool:
    closed = day in _nyse_holidays(day.year) or day in UNSCHEDULED_CLOSURES
    return day.weekday() < 5 and not closed


def _text(row: dict[str, object], key: str) -> str:
    value = row[key]
    assert isinstance(value, str), f"{row['event_id']}: {key} is not a string"
    return value


@pytest.fixture(scope="module")
def library() -> dict[str, object]:
    loaded = json.loads(EVENTS_FILE.read_text("utf-8"))
    assert isinstance(loaded, dict)
    assert set(loaded) == {"library_version", "events"}
    return loaded


@pytest.fixture(scope="module")
def rows(library: dict[str, object]) -> list[dict[str, object]]:
    events = library["events"]
    assert isinstance(events, list)
    assert events
    assert all(isinstance(row, dict) for row in events)
    return events


def test_session_calendar_knows_the_closed_days() -> None:
    closed = ["2001-09-14", "2014-11-27", "2016-03-25", "2021-12-24", "2022-06-20", "2023-01-16"]
    open_days = ["2001-09-17", "2014-11-28", "2022-01-03", "2023-10-09", "2026-01-05"]
    assert not any(_is_session(date.fromisoformat(day)) for day in closed)
    assert all(_is_session(date.fromisoformat(day)) for day in open_days)


def test_ids_are_unique_and_sorted(
    library: dict[str, object], rows: list[dict[str, object]]
) -> None:
    version = library["library_version"]
    assert isinstance(version, str)
    assert ID_PATTERN.fullmatch(version)
    ids = [_text(row, "event_id") for row in rows]
    assert all(ID_PATTERN.fullmatch(event_id) for event_id in ids)
    assert len(ids) == len(set(ids))
    assert ids == sorted(ids)
    assert all(set(row) == FIELDS for row in rows)


def test_every_first_session_is_an_nyse_session(rows: list[dict[str, object]]) -> None:
    for row in rows:
        day = date.fromisoformat(_text(row, "first_session"))
        assert date(2000, 1, 1) <= day <= date.today(), row["event_id"]
        assert _is_session(day), f"{row['event_id']}: {day} is not an NYSE session"


def test_quotes_names_and_sources_are_short_and_single_line(rows: list[dict[str, object]]) -> None:
    for row in rows:
        quote, name = _text(row, "quote"), _text(row, "name")
        publisher, url = _text(row, "publisher"), _text(row, "source_url")
        assert 1 <= len(quote.split()) <= 25, row["event_id"]
        assert 1 <= len(name) <= 80, row["event_id"]
        assert 1 <= len(publisher) <= 120, row["event_id"]
        assert all("\n" not in text for text in (quote, name, publisher)), row["event_id"]
        assert url.startswith("https://"), row["event_id"]


def test_types_features_and_yardsticks_come_from_the_closed_lists(
    rows: list[dict[str, object]],
) -> None:
    for row in rows:
        allowed = FEATURES[_text(row, "event_type")]
        features = row["features"]
        assert isinstance(features, dict)
        assert set(features) == set(allowed), row["event_id"]
        assert all(features[key] in values for key, values in allowed.items()), row["event_id"]
        yardsticks = row["yardsticks_available"]
        assert isinstance(yardsticks, list)
        assert set(yardsticks) <= YARDSTICKS, row["event_id"]
        assert yardsticks == sorted(set(yardsticks)), row["event_id"]


def _sessions_between(first: date, later: date) -> int:
    count, day = 0, first
    while day < later:
        day += timedelta(days=1)
        count += _is_session(day)
    return count


def test_events_of_one_type_are_more_than_20_sessions_apart(
    rows: list[dict[str, object]],
) -> None:
    assert _sessions_between(date(2025, 4, 3), date(2025, 4, 9)) == 4
    by_type: dict[str, list[date]] = {}
    for row in rows:
        day = date.fromisoformat(_text(row, "first_session"))
        by_type.setdefault(_text(row, "event_type"), []).append(day)
    for event_type, days in by_type.items():
        ordered = sorted(days)
        for earlier, later in pairwise(ordered):
            gap = _sessions_between(earlier, later)
            assert gap > 20, f"{event_type}: {earlier} and {later} are {gap} sessions apart"
