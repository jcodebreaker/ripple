import re
from datetime import date

from ripple_contracts.evidence import normalise

HEADER_CHARS = 3_000
MONTHS = {
    name: index
    for index, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sept", "sep"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
WRITTEN = re.compile(
    rf"\b(?P<month>{MONTH})\.?\s+(?P<day>\d{{1,2}}),?\s+(?P<year>(?:19|20)\d{{2}})\b"
)
DAY_FIRST = re.compile(
    rf"\b(?P<day>\d{{1,2}})\s+(?P<month>{MONTH})\.?,?\s+(?P<year>(?:19|20)\d{{2}})\b"
)
ISO = re.compile(r"\b(?P<year>(?:19|20)\d{2})-(?P<month>\d{2})-(?P<day>\d{2})\b")


def _built(match: re.Match[str]) -> date | None:
    month = match["month"]
    number = MONTHS[month] if month in MONTHS else int(month)
    try:
        return date(int(match["year"]), number, int(match["day"]))
    except ValueError:
        return None


def first_date(text: str) -> date | None:
    folded = normalise(text)
    found = [
        (m.start(), built)
        for pattern in (WRITTEN, DAY_FIRST, ISO)
        for m in pattern.finditer(folded)
        if (built := _built(m)) is not None
    ]
    return min(found)[1] if found else None


def source_date(published_at: date | None, quote: str, text: str) -> date | None:
    if published_at is not None:
        return published_at
    return first_date(quote) or first_date(text[:HEADER_CHARS])
