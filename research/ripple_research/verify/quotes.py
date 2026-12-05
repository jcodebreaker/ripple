from collections.abc import Sequence
from dataclasses import dataclass

from ripple_contracts.enums import ClaimUnit, EdgeType, SourceTier, VerifierResult
from ripple_contracts.evidence import find_spans
from ripple_contracts.models import Entity, FilingMeta
from ripple_research.text.names import context_window, is_mentioned
from ripple_research.text.numbers import cuts_a_number
from ripple_research.verify.filing import fiscal_end, source_problem
from ripple_research.verify.tie import NOT_STATED, ValueClaim, located_value, tie_value

CONTEXT_CHARS = 600
MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = 400
BAD_LENGTH = "quote length is outside 20 to 400 characters"
NOT_FOUND = "quote not found in the stored document"
CUT_NUMBER = "the quote starts or ends inside a number"
WRONG_COMPANIES = "the claim's companies do not match the slot's companies"
NOT_FILING = "numeric exposure values are accepted only from filing documents"
NOT_EDGE = "values are read only for edges between two companies"
NOT_SUPPLIER = "revenue-share values are read only for supplier edges"


@dataclass(frozen=True)
class ClaimCheck:
    quote: str
    value: float | None
    unit: ClaimUnit
    period: str | None
    resolved_ids: frozenset[str]
    slot_entities: tuple[Entity, ...]
    universe: Sequence[Entity] = ()
    tier: SourceTier = SourceTier.FILING
    meta: FilingMeta | None = None
    edge_type: EdgeType | None = None


@dataclass(frozen=True)
class Verification:
    result: VerifierResult
    span: tuple[int, int] | None
    reason: str | None
    value: float | None = None
    period: str | None = None
    value_span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Located:
    span: tuple[int, int] | None
    reason: str | None


def _failed(span: tuple[int, int] | None, reason: str) -> Verification:
    return Verification(VerifierResult.FAILED, span, reason)


def locate_quote(text: str, quote: str) -> Located:
    length = len(quote.strip())
    if not MIN_QUOTE_CHARS <= length <= MAX_QUOTE_CHARS:
        return Located(None, BAD_LENGTH)
    spans = list(find_spans(text, quote))
    if not spans:
        return Located(None, NOT_FOUND)
    clean = [s for s in spans if not cuts_a_number(text, s)]
    if not clean:
        return Located(spans[0], CUT_NUMBER)
    return Located(clean[0], None)


def named_near(text: str, span: tuple[int, int], entity: Entity) -> bool:
    start, end = context_window(text, span, CONTEXT_CHARS)
    return is_mentioned(text[start:end], entity)


def _entities_problem(
    text: str, span: tuple[int, int], check: ClaimCheck, filers: set[str]
) -> str | None:
    wanted = {e.entity_id for e in check.slot_entities}
    if check.resolved_ids != wanted:
        return WRONG_COMPANIES
    for entity in check.slot_entities:
        if entity.entity_id not in filers and not named_near(text, span, entity):
            return f"{entity.short_name} is not named in the quote's sentence or paragraph"
    return None


def _value_problem(check: ClaimCheck) -> str | None:
    if check.tier != SourceTier.FILING:
        return NOT_FILING
    return source_problem(check.meta, check.slot_entities[1])


def _valued(text: str, span: tuple[int, int], check: ClaimCheck) -> Verification:
    if check.value is None or len(check.slot_entities) != 2:
        return _failed(span, NOT_STATED if check.value is None else NOT_EDGE)
    if check.edge_type is not EdgeType.SUPPLIER:
        return _failed(span, NOT_SUPPLIER)
    claim = ValueClaim(
        text=text,
        span=span,
        value=check.value,
        unit=check.unit,
        period=check.period,
        counterparty=check.slot_entities[0],
        owner=check.slot_entities[1],
        universe=list({e.entity_id: e for e in (*check.universe, *check.slot_entities)}.values()),
        fiscal_end=fiscal_end(check.meta, text),
    )
    problem = _value_problem(check)
    if problem is not None:
        return Verification(VerifierResult.FAILED, span, problem, value_span=located_value(claim))
    tie = tie_value(claim)
    if tie.value is None:
        return Verification(
            VerifierResult.FAILED, span, tie.reason or NOT_STATED, None, None, tie.value_span
        )
    return Verification(VerifierResult.EXACT, span, None, tie.value, tie.period, tie.value_span)


def verify_claim(text: str, check: ClaimCheck, filers: set[str]) -> Verification:
    located = locate_quote(text, check.quote)
    if located.span is None or located.reason is not None:
        return _failed(located.span, located.reason or NOT_FOUND)
    span = located.span
    problem = _entities_problem(text, span, check, filers)
    if problem is not None:
        return _failed(span, problem)
    if check.value is None:
        return Verification(VerifierResult.PARTIAL, span, None)
    return _valued(text, span, check)
