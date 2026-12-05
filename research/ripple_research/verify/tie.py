import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from ripple_contracts.enums import ClaimUnit
from ripple_contracts.evidence import normalise
from ripple_contracts.models import Entity
from ripple_research.text.grammar import NOT_TEMPLATE, Parties, Phrase, Token, match_template
from ripple_research.text.names import mention_spans
from ripple_research.text.numbers import (
    ParsedNumber,
    close,
    has_fraction_character,
    parse_numbers,
    year_mentions,
)
from ripple_research.text.sentences import (
    covers,
    narrow_bounds,
    previous_sentence,
    sentence_bounds,
)

NOT_STATED = "the value is not stated in the quote"
FRACTION_CHARACTER = "the quote writes the number with a fraction character"
RUN_TOGETHER = "the number runs into another number"
DISQUALIFIED = "the sentence has a word that changes what the number measures"
RANGE = "the sentence states a range"
PERIOD_MISSING = "no year is tied to the number and the document's fiscal year is unknown"
PERIOD_FORM = "the claimed period is not a single fiscal year"
PERIOD_MISMATCH = "the claimed period differs from the year tied to the number"
FUTURE = "the number's year is later than the document's own fiscal year"
CALENDAR = "a calendar year in a filing whose fiscal year does not end in December"
YEAR_END = "the period's year-end date is not the document's fiscal year-end"
AMBIGUOUS = "the value appears more than once in the quote with different years"
SPLIT = "the number's sentence runs on past a semicolon, tab, pipe or ellipsis"
SCOPED = "the text before the number's sentence points to another business or reporting scope"
YEAR_END_DAYS = 7
DECEMBER = 12
JANUARY = 1
SCOPE = (
    r"discontinu\w*|acqui\w*|subsidiar\w*|joint ventures?|investees?|predecessors?|divest\w*"
    r"|merg(?:e|er|ers|ed|es|ing)|former\w*|spin\w*|spun|carve\w*|held for sale|sold"
    r"|dispos\w*|deconsolidat\w*|divisions?|affiliat\w*|equity[- ]method|segments?"
    r"|wholly[- ]owned|(?:business|operating) units?"
)
SCOPE_LOOKBACK = 2
SCOPE_PATTERN = re.compile(rf"\b(?:{SCOPE})\b")
DISQUALIFIER = re.compile(
    rf"\b(?:{SCOPE}|not|no|never|neither|nor|without|exclud\w*|except\w*|other than|unlike|instead"
    r"|rather|besides|apart from|expect\w*|anticipat\w*|estimat\w*|forecast\w*|project\w*"
    r"|guidance|outlook|target\w*|plan\w*|if|would|could|might|will|should|loss|lose"
    r"|lost|gain\w*|tax\w*|discount\w*|deferred|unbilled|segments?|non-gaap|adjusted"
    r"|pro forma|combined|cumulative\w*|since|through|via|indirect\w*|resell\w*|distribut\w*"
    r"|integrator\w*|partner\w*|compet\w*|similar|like|weeks?|season\w*|calendar|ytd"
    r"|year[- ]to[- ]date|last|earlier|prior|previous|preceding|ago|receivables?|payables?"
    r"|increase[ds]?|increasing|decrease[ds]?|decreasing|grew|grow(?:s|th|ing)?"
    r"|declin(?:e|ed|es|ing)|rose|rise[sn]?|fell|fall(?:s|en)?|drop(?:s|ped)?|more than"
    r"|or more|less than|or less|at least|at most|up to|fewer than|greater than|in excess of"
    r"|exceed(?:s|ed|ing)?|over|above|below|under|nearly|almost|basis points?|bps|margins?"
    r"|backlog|inventor(?:y|ies)|purchase[sd]?|quarters?|q[1-4]|months?|half)\b"
)
RANGE_PATTERN = re.compile(
    r"\d\s?%?\s?(?:-|\u2013|\u2014|to|through)\s?\$?\d|\bbetween\b[^;]*\d[^;]*\band\b[^;]*\d"
)
NOT_ANNUAL = re.compile(r"\b(?:q[1-4]|quarters?|half|h[12]|months?|ytd|year[- ]to[- ]date)\b")


@dataclass(frozen=True)
class ValueClaim:
    text: str
    span: tuple[int, int]
    value: float
    unit: ClaimUnit
    period: str | None
    counterparty: Entity
    owner: Entity
    universe: Sequence[Entity]
    fiscal_end: date | None


@dataclass(frozen=True)
class Tie:
    value: float | None
    reason: str | None
    period: str | None = None
    value_span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Reading:
    year: int | None
    reason: str | None


def _shifted(number: ParsedNumber, offset: int) -> ParsedNumber:
    return ParsedNumber(number.value, number.unit, number.start + offset, number.end + offset)


def _runs_into(text: str, number: ParsedNumber) -> bool:
    before = text[max(0, number.start - 2) : number.start]
    after = text[number.end : number.end + 2]
    return re.fullmatch(r"\d\s", before) is not None or re.fullmatch(r"\s\d", after) is not None


def sentence_tokens(claim: ValueClaim, text: str) -> list[Token]:
    names = [
        Token("e", entity.entity_id, span)
        for entity in claim.universe
        for span in mention_spans(text, entity)
    ]
    numbers = [n for n in parse_numbers(text) if n.unit == claim.unit]
    return [*names, *(Token("n", str(i), (n.start, n.end)) for i, n in enumerate(numbers))]


def fiscal_label(end: date) -> int:
    early = end.month == JANUARY and end.day <= YEAR_END_DAYS
    return end.year - 1 if early else end.year


def _on(end: date, year: int) -> date:
    return date(year, end.month, min(end.day, 28))


def _same_year_end(stated: date, end: date) -> bool:
    gaps = (abs((stated - _on(end, stated.year + shift)).days) for shift in (-1, 0, 1))
    return min(gaps) <= YEAR_END_DAYS


def _phrase_year(phrase: Phrase, end: date) -> int | None:
    if phrase.month is None or phrase.day is None:
        return fiscal_label(_on(end, phrase.year)) if phrase.ending else phrase.year
    try:
        stated = date(phrase.year, phrase.month, phrase.day)
    except ValueError:
        return None
    return fiscal_label(stated) if _same_year_end(stated, end) else None


def tied_year(phrase: Phrase | None, end: date | None) -> Reading:
    if end is None:
        return Reading(None, PERIOD_MISSING)
    if phrase is None:
        return Reading(fiscal_label(end), None)
    if phrase.calendar and end.month != DECEMBER:
        return Reading(None, CALENDAR)
    year = _phrase_year(phrase, end)
    if year is None:
        return Reading(None, YEAR_END)
    if year > fiscal_label(end):
        return Reading(None, FUTURE)
    return Reading(year, None)


def _lookback(text: str, start: int) -> str:
    earlier = start
    for _ in range(SCOPE_LOOKBACK):
        earlier -= len(previous_sentence(text, earlier))
    return text[earlier:start]


def _context_problem(text: str, number: ParsedNumber) -> str | None:
    wide = sentence_bounds(text, number.start)
    if SCOPE_PATTERN.search(normalise(_lookback(text, wide[0]))):
        return SCOPED
    sentence = normalise(text[slice(*wide)])
    if DISQUALIFIER.search(sentence):
        return DISQUALIFIED
    if RANGE_PATTERN.search(sentence):
        return RANGE
    if not covers(text, narrow_bounds(text, number.start), wide):
        return SPLIT
    return None


def _reading(claim: ValueClaim, number: ParsedNumber) -> Reading:
    if _runs_into(claim.text, number):
        return Reading(None, RUN_TOGETHER)
    problem = _context_problem(claim.text, number)
    if problem is not None:
        return Reading(None, problem)
    start, end = narrow_bounds(claim.text, number.start)
    tokens = sentence_tokens(claim, claim.text[start:end])
    place = (number.start - start, number.end - start)
    target = next((t for t in tokens if t.kind == "n" and t.span == place), None)
    if target is None:
        return Reading(None, NOT_TEMPLATE)
    parties = Parties(claim.counterparty.entity_id, claim.owner.entity_id)
    found = match_template(claim.text[start:end], tokens, target, parties)
    if found.reason is not None:
        return Reading(None, found.reason)
    return tied_year(found.phrase, claim.fiscal_end)


def claimed_period(period: str | None) -> tuple[int | None, str | None]:
    if period is None or not period.strip():
        return None, None
    if NOT_ANNUAL.search(normalise(period)):
        return None, PERIOD_FORM
    years = {y.year for y in year_mentions(period)}
    return (years.pop(), None) if len(years) == 1 else (None, PERIOD_FORM)


def value_hits(claim: ValueClaim) -> list[ParsedNumber]:
    low = sentence_bounds(claim.text, claim.span[0])[0]
    high = sentence_bounds(claim.text, max(claim.span[0], claim.span[1] - 1))[1]
    found = [_shifted(n, low) for n in parse_numbers(claim.text[low:high])]
    return [
        n
        for n in found
        if claim.span[0] <= n.start
        and n.end <= claim.span[1]
        and n.unit == claim.unit
        and close(claim.value, n.value, claim.unit)
    ]


def located_value(claim: ValueClaim) -> tuple[int, int] | None:
    hits = value_hits(claim)
    return (hits[0].start, hits[0].end) if hits else None


def _tied(claim: ValueClaim, hits: list[ParsedNumber], wanted: int | None) -> Tie:
    located = (hits[0].start, hits[0].end)
    readings = [(n, _reading(claim, n)) for n in hits]
    good = [(n, r.year) for n, r in readings if r.year is not None]
    if not good:
        return Tie(None, readings[0][1].reason, None, located)
    matching = [(n, year) for n, year in good if wanted is None or year == wanted]
    if not matching:
        return Tie(None, PERIOD_MISMATCH, None, located)
    if len({year for _, year in matching}) > 1:
        return Tie(None, AMBIGUOUS, None, located)
    number, year = matching[0]
    return Tie(number.value, None, f"FY{year}", (number.start, number.end))


def tie_value(claim: ValueClaim) -> Tie:
    hits = value_hits(claim)
    located = (hits[0].start, hits[0].end) if hits else None
    if has_fraction_character(claim.text[claim.span[0] : claim.span[1]]):
        return Tie(None, FRACTION_CHARACTER, None, located)
    wanted, problem = claimed_period(claim.period)
    if problem is not None:
        return Tie(None, problem, None, located)
    if not hits:
        return Tie(None, NOT_STATED)
    return _tied(claim, hits, wanted)
