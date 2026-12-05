import re
from collections.abc import Sequence
from datetime import date, datetime

from ripple_contracts.evidence import normalise
from ripple_contracts.models import EventRecord
from ripple_research.text.dates import HEADER_CHARS
from ripple_research.text.names import name_key
from ripple_research.verify.sessions import (
    next_session,
    reaction_session,
    session_on_or_after,
    sessions_apart,
)

DUPLICATE_DAYS = 3
DUPLICATE_SESSIONS = 1
TAG_LOOKBACK_CHARS = 160
AFTER_CLOSE = re.compile(
    r"\bafter\s+(?:the\s+)?(?:market|trading)\s+(?:close[sd]?|closing)\b"
    r"|\bafter\s+(?:the\s+)?close\s+of\s+(?:the\s+)?(?:market|trading)\b"
)
EXCHANGE_TAG = re.compile(
    r"\((?:NASDAQ|NYSE|Nasdaq|NYSE American)(?:\s*GS)?\s*:\s*([A-Z][A-Z.]{0,5})\)"
)
DUPLICATE = "the event is already in the database"


def tag_follows_name(window: str, company: str, symbol: str) -> bool:
    wanted = name_key(company)
    for match in EXCHANGE_TAG.finditer(window):
        if match[1] != symbol or not wanted:
            continue
        before = name_key(window[max(0, match.start() - TAG_LOOKBACK_CHARS) : match.start()])
        if before == wanted or before.endswith(" " + wanted):
            return True
    return False


def near(first: date, second: date) -> bool:
    if abs((first - second).days) <= DUPLICATE_DAYS:
        return True
    return sessions_apart(first, second) <= DUPLICATE_SESSIONS


def known_event(existing: Sequence[EventRecord], record: EventRecord) -> EventRecord | str | None:
    same = [e for e in existing if e.event_id == record.event_id]
    if same:
        return same[0]
    close_by = sorted(
        (
            e
            for e in existing
            if e.yf_symbol == record.yf_symbol and near(e.event_date, record.event_date)
        ),
        key=lambda e: (e.event_date, e.event_id),
    )
    same_source = [e for e in close_by if e.source_url == record.source_url]
    if same_source:
        return same_source[0]
    return DUPLICATE if close_by else None


def event_session(accepted: datetime | None, text: str, window: str, dated: date) -> date:
    if accepted is not None:
        return reaction_session(accepted)
    if AFTER_CLOSE.search(normalise(window + " " + text[:HEADER_CHARS])):
        return next_session(dated)
    return session_on_or_after(dated)
