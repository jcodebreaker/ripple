from datetime import date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
CLOSE = time(16, 0)
HALF_DAY_CLOSE = time(13, 0)
THURSDAY = 3
SATURDAY = 5
JUNETEENTH_FROM = 2022
FAR_DAYS = 31
SPECIAL_CLOSURES = frozenset(
    {
        date(2001, 9, 11),
        date(2001, 9, 12),
        date(2001, 9, 13),
        date(2001, 9, 14),
        date(2004, 6, 11),
        date(2007, 1, 2),
        date(2012, 10, 29),
        date(2012, 10, 30),
        date(2018, 12, 5),
        date(2025, 1, 9),
    }
)


def _weekday_on(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    following = date(year + month // 12, month % 12 + 1, 1)
    last = following - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    if day.weekday() == SATURDAY:
        return day - timedelta(days=1)
    if day.weekday() == SATURDAY + 1:
        return day + timedelta(days=1)
    return day


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    j = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * j) // 433
    month = (h + j - 7 * m + 90) // 25
    return date(year, month, (h + j - 7 * m + 33 * month + 19) % 32)


@cache
def holidays(year: int) -> frozenset[date]:
    new_year = date(year, 1, 1)
    days = {
        _observed(new_year) if new_year.weekday() != SATURDAY else new_year,
        _weekday_on(year, 1, 0, 3),
        _weekday_on(year, 2, 0, 3),
        _easter(year) - timedelta(days=2),
        _last_weekday(year, 5, 0),
        _observed(date(year, 7, 4)),
        _weekday_on(year, 9, 0, 1),
        _weekday_on(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
    }
    if year >= JUNETEENTH_FROM:
        days.add(_observed(date(year, 6, 19)))
    return frozenset(days)


def is_session(day: date) -> bool:
    if day.weekday() >= SATURDAY or day in SPECIAL_CLOSURES:
        return False
    return day not in holidays(day.year)


def session_on_or_after(day: date) -> date:
    while not is_session(day):
        day += timedelta(days=1)
    return day


def session_on_or_before(day: date) -> date:
    while not is_session(day):
        day -= timedelta(days=1)
    return day


def next_session(day: date) -> date:
    return session_on_or_after(day + timedelta(days=1))


@cache
def half_days(year: int) -> frozenset[date]:
    days = {_weekday_on(year, 11, THURSDAY, 4) + timedelta(days=1), date(year, 12, 24)}
    july_third = date(year, 7, 3)
    if july_third.weekday() <= THURSDAY:
        days.add(july_third)
    return frozenset(d for d in days if is_session(d))


def closing_time(day: date) -> time:
    return HALF_DAY_CLOSE if day in half_days(day.year) else CLOSE


def reaction_session(moment: datetime) -> date:
    local = moment.astimezone(NEW_YORK)
    if local.time() >= closing_time(local.date()):
        return next_session(local.date())
    return session_on_or_after(local.date())


def sessions_apart(first: date, second: date) -> int:
    low, high = sorted((session_on_or_after(first), session_on_or_after(second)))
    if (high - low).days > FAR_DAYS:
        return (high - low).days
    count = 0
    while low < high:
        low = next_session(low)
        count += 1
    return count
