import re
from dataclasses import dataclass

from ripple_contracts.evidence import normalise, normalise_with_map
from ripple_data.seeding.models import SeedTable

PERCENT_PATTERN = re.compile(
    r"(?<![\d.])(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?:%|percent\b|per cent\b)",
    re.IGNORECASE,
)
CELL = re.compile(r"\s*(?:\*|(\d{1,3}(?:\.\d+)?)(?:\s*%)?)(?![\d.,])")
CLAUSE_END = re.compile(r"[;:]|\.(?=\s|$)")
REVENUE_WORDS = re.compile(r"\b(?:revenues?|sales)\b", re.IGNORECASE)
MEASURE_WORDS = re.compile(
    r"\b(?:receivables?|increased?|increases|increasing|grew|growth|declined?|declines|"
    r"declining|more than|or more|less than|at least)\b",
    re.IGNORECASE,
)
RANGE = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)?\s*(?:%|percent)?\s*(?:-|–|to)\s*\d+(?:\.\d+)?\s*(?:%|percent)|"
    r"between\s+\d+(?:\.\d+)?\s*(?:%|percent)?\s+and\s+\d",
    re.IGNORECASE,
)
TOLERANCE = 0.0005


@dataclass(frozen=True)
class Tied:
    start: int
    end: int
    fraction: float


def _as_float(text: str) -> float:
    return float(text.replace(",", ""))


def numbers_in(quote: str) -> list[Tied]:
    return [
        Tied(m.start(1), m.end(), _as_float(m.group(1)) / 100.0)
        for m in PERCENT_PATTERN.finditer(quote)
    ]


def percent_fractions(quote: str) -> list[float]:
    return sorted({t.fraction for t in numbers_in(quote)})


def table_cell(quote: str, table: SeedTable, period: str | None) -> Tied | None:
    if period not in table.columns:
        return None
    row = quote.find(table.row)
    if row < 0:
        return None
    position = row + len(table.row)
    for column in range(len(table.columns)):
        cell = CELL.match(quote, position)
        if cell is None:
            return None
        if column == table.columns.index(period):
            number = cell.group(1)
            return Tied(cell.start(1), cell.end(), _as_float(number) / 100.0) if number else None
        position = cell.end()
    return None


def clause_of(quote: str, start: int, end: int) -> str:
    left = 0
    for found in CLAUSE_END.finditer(quote, 0, start):
        left = found.end()
    right = CLAUSE_END.search(quote, end)
    return quote[left : right.start() if right else len(quote)]


def measure_problem(quote: str, tied: Tied) -> str | None:
    clause = clause_of(quote, tied.start, tied.end)
    if not REVENUE_WORDS.search(clause):
        return "no revenue or sales word in the number's clause"
    measure = MEASURE_WORDS.search(clause) or RANGE.search(clause)
    if measure:
        return f"measure '{measure.group(0)}' changes the number's meaning"
    return None


def tied_number(quote: str, value: float) -> Tied | None:
    return next((t for t in numbers_in(quote) if abs(t.fraction - value) <= TOLERANCE), None)


def tied_for(
    quote: str, value: float, table: SeedTable | None = None, period: str | None = None
) -> Tied | None:
    if table is None:
        return tied_number(quote, value)
    cell = table_cell(quote, table, period)
    return cell if cell is not None and abs(cell.fraction - value) <= TOLERANCE else None


def quote_supports(quote: str, value: float) -> bool:
    return tied_number(quote, value) is not None


def value_problem(quote: str, value: float) -> str | None:
    tied = tied_number(quote, value)
    if tied is None:
        return f"value {value} not found in its quote"
    return measure_problem(quote, tied)


def value_span(
    document: str,
    quote: str,
    value: float,
    table: SeedTable | None = None,
    period: str | None = None,
) -> tuple[int, int]:
    needle = normalise(quote)
    mapped = normalise_with_map(document)
    position = mapped.text.find(needle)
    folded = None if table is None else table.model_copy(update={"row": normalise(table.row)})
    tied = tied_for(needle, value, folded, period)
    if position < 0 or tied is None or not needle:
        raise ValueError(f"value {value} cannot be placed in the document")
    return mapped.origin[position + tied.start], mapped.origin[position + tied.end - 1] + 1
