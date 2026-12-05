import re
from datetime import date, timedelta

from ripple_data.seeding.models import SeedEdge

FILER = re.compile(r"/Archives/edgar/data/(\d+)/")
FOLDER = re.compile(r"/Archives/edgar/data/\d+/(\d{10})(\d{2})(\d{6})/")
PRIOR_YEAR_DAYS = range(300, 401)
DAY = timedelta(days=1)

type Annuals = dict[str, tuple[str, date]]


def _later(newer: SeedEdge, older: SeedEdge) -> bool:
    aware = newer.recorded_at.tzinfo is not None and older.recorded_at.tzinfo is not None
    return aware and newer.recorded_at > older.recorded_at


def is_superseded(edge: SeedEdge, edges: list[SeedEdge]) -> bool:
    return any(
        other.edge_id == edge.edge_id
        and _later(other, edge)
        and (
            (other.valid_to is None and edge.valid_to is None)
            or other.valid_from == edge.valid_from
        )
        for other in edges
    )


def filers(edge: SeedEdge) -> list[str]:
    found = (FILER.search(claim.doc_url) for claim in edge.claims)
    return sorted({m.group(1).zfill(10) for m in found if m is not None})


def accession_of(url: str) -> str | None:
    found = FOLDER.search(url)
    return "-".join(found.groups()) if found else None


def prior_year_end(period: date, year_ends: set[date]) -> date | None:
    earlier = [d for d in year_ends if (period - d).days in PRIOR_YEAR_DAYS]
    return max(earlier) if len(earlier) == 1 else None


def fiscal_starts(edge: SeedEdge, annuals: Annuals, year_ends: dict[str, set[date]]) -> set[date]:
    if not edge.period.startswith("FY"):
        return set()
    starts = set()
    for claim in edge.claims:
        cited = annuals.get(accession_of(claim.doc_url) or "")
        if cited is None or str(cited[1].year) != edge.period[2:]:
            continue
        prior = prior_year_end(cited[1], year_ends.get(cited[0], set()))
        if prior is not None:
            starts.add(prior + DAY)
    return starts


def _problem(edge: SeedEdge, annuals: Annuals, year_ends: dict[str, set[date]]) -> str | None:
    where = f"edge {edge.edge_id} ({edge.period}): valid_from {edge.valid_from}"
    hits = [cik for cik in filers(edge) if edge.valid_from in year_ends.get(cik, set())]
    if hits:
        return f"{where} is a fiscal year-end of CIK {hits[0]}; a fiscal year starts the day after"
    starts = fiscal_starts(edge, annuals, year_ends)
    if starts and edge.valid_from not in starts:
        expected = ", ".join(sorted(d.isoformat() for d in starts))
        return f"{where} is not the day after the prior fiscal year-end ({expected})"
    return None


def year_end_problems(edges: list[SeedEdge], annuals: Annuals) -> list[str]:
    year_ends: dict[str, set[date]] = {}
    for cik, period in annuals.values():
        year_ends.setdefault(cik, set()).add(period)
    current = [edge for edge in edges if not is_superseded(edge, edges)]
    return [p for edge in current if (p := _problem(edge, annuals, year_ends)) is not None]
