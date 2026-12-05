import re
from collections.abc import Iterable
from datetime import date

from ripple_contracts.evidence import normalise
from ripple_contracts.models import Entity, FilingMeta
from ripple_research.text.dates import MONTH, MONTHS

COVER_CHARS = 3_000
ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"})
COVER = re.compile(
    rf"\bfor the fiscal year ended\s+(?P<month>{MONTH})\.?\s+(?P<day>\d{{1,2}}),?\s+"
    r"(?P<year>(?:19|20)\d{2})\b"
)
NO_META = "the filing's form and registrant are unknown"
NOT_ANNUAL = "values are read only from an annual report (10-K, 20-F or 40-F)"
EXHIBIT = "the document is an exhibit, not the annual report itself"


def cik_value(cik: str | None) -> int | None:
    if cik is None or not cik.strip().isdigit():
        return None
    return int(cik)


def registrants(meta: FilingMeta | None, entities: Iterable[Entity]) -> set[str]:
    if meta is None or (filer := cik_value(meta.registrant_cik)) is None:
        return set()
    return {e.entity_id for e in entities if cik_value(e.cik) == filer}


def cover_end(text: str) -> date | None:
    found = COVER.search(normalise(text[:COVER_CHARS]))
    if found is None:
        return None
    try:
        return date(int(found["year"]), MONTHS[found["month"]], int(found["day"]))
    except ValueError:
        return None


def fiscal_end(meta: FilingMeta | None, text: str) -> date | None:
    if meta is not None and meta.period_of_report is not None:
        return meta.period_of_report
    return cover_end(text)


def source_problem(meta: FilingMeta | None, owner: Entity) -> str | None:
    if meta is None:
        return NO_META
    form = meta.form_type.strip().upper()
    if form not in ANNUAL_FORMS:
        return NOT_ANNUAL
    if meta.document_type.strip().upper() != form:
        return EXHIBIT
    if owner.entity_id not in registrants(meta, [owner]):
        return f"the filing's registrant is not {owner.short_name}"
    return None
