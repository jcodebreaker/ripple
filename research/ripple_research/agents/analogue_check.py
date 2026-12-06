import hashlib
from dataclasses import dataclass
from datetime import date

from ripple_contracts.enums import ClaimUnit, SlotKind, VerifierResult
from ripple_contracts.errors import RippleError
from ripple_contracts.evidence import find_span, scored_evidence
from ripple_contracts.hashing import claim_id
from ripple_contracts.models import (
    AnalogueSet,
    Claim,
    Document,
    Entity,
    EventRecord,
    Evidence,
    EvidenceAdded,
    FilingMeta,
    RunError,
    Slot,
)
from ripple_research.agents.analogue import FEATURE_VALUES
from ripple_research.agents.findings import AnalogueFindings
from ripple_research.errors import error_code
from ripple_research.schemas import ProposedEvent
from ripple_research.slots.pools import stored_evidence
from ripple_research.state.context import RunContext
from ripple_research.text.dates import source_date
from ripple_research.text.names import (
    context_window,
    document_filers,
    is_mentioned,
    resolve_name,
)
from ripple_research.verify.as_of import as_of_cut
from ripple_research.verify.events import event_session, known_event, tag_follows_name
from ripple_research.verify.filing import registrants
from ripple_research.verify.quotes import CONTEXT_CHARS, MAX_QUOTE_CHARS, MIN_QUOTE_CHARS

DATE_TOLERANCE_DAYS = 4
FULL_SET = 30.0
BAD_LENGTH = "quote length is outside 20 to 400 characters"
NOT_FOUND = "quote not found in the stored document"
NO_TICKER = "the company is outside the universe and the source does not state its ticker"
NO_DATE = "the source has no date to check the event against"
WRONG_DATE = "the event date does not match the source's date"
PROVIDER_TEXT = "text from a search provider's extract cannot date an event"


@dataclass(frozen=True)
class EventCheck:
    record: EventRecord | None
    span: tuple[int, int] | None
    reason: str | None


@dataclass(frozen=True)
class Source:
    document: Document
    text: str
    meta: FilingMeta | None = None
    extracted_by: str | None = None


def source_filers(source: Source, entity: Entity) -> set[str]:
    if source.meta is not None:
        return registrants(source.meta, [entity])
    return document_filers(source.document, [entity])


def event_id(symbol: str, event_date: str, shock_class: str) -> str:
    key = f"{shock_class}:{symbol.upper()}:{event_date}"
    return "evt_rs_" + hashlib.sha256(key.encode()).hexdigest()[:12]


def _company(
    proposed: ProposedEvent, universe: list[Entity], source: Source, window: str
) -> tuple[Entity | None, str] | str:
    matches = resolve_name(proposed.company, universe)
    if matches:
        entity = matches[0]
        named = entity.entity_id in source_filers(source, entity)
        if not (named or is_mentioned(window, entity)):
            return f"{proposed.company} is not named in or near the quote"
        return entity, entity.yf_symbol
    symbol = proposed.yf_symbol.strip().upper()
    if not tag_follows_name(window, proposed.company, symbol):
        return NO_TICKER
    return None, symbol


def _features(shock_class: str, proposed: ProposedEvent) -> dict[str, str]:
    allowed = FEATURE_VALUES.get(shock_class, {})
    return {t.key: t.value for t in proposed.features if t.value in allowed.get(t.key, ())}


def _dated(proposed: ProposedEvent, source: Source, window: str) -> date | str:
    dated = source_date(source.document.published_at, proposed.quote, source.text)
    if dated is None:
        return NO_DATE
    accepted = source.meta.accepted_at if source.meta else None
    session = event_session(accepted, source.text, window, dated)
    apart = min(abs((d - proposed.event_date).days) for d in (dated, session))
    return WRONG_DATE if apart > DATE_TOLERANCE_DAYS else session


def _record(
    context: RunContext, proposed: ProposedEvent, source: Source, span: tuple[int, int]
) -> EventRecord | str:
    low, high = context_window(source.text, span, CONTEXT_CHARS)
    window = source.text[low:high]
    found = _company(proposed, context.kb.list_entities(), source, window)
    if isinstance(found, str):
        return found
    entity, symbol = found
    session = _dated(proposed, source, window)
    if isinstance(session, str):
        return session
    shock_class = context.working_spec().shock.shock_class
    return EventRecord(
        event_id=event_id(symbol, session.isoformat(), shock_class),
        shock_class=shock_class,
        entity_id=entity.entity_id if entity is not None else None,
        yf_symbol=symbol,
        name=entity.name if entity is not None else proposed.company[:120],
        event_date=session,
        features=_features(shock_class, proposed),
        source_url=source.document.url,
        quote=source.text[span[0] : span[1]],
    )


def check_event(context: RunContext, proposed: ProposedEvent, source: Source) -> EventCheck:
    if not MIN_QUOTE_CHARS <= len(proposed.quote.strip()) <= MAX_QUOTE_CHARS:
        return EventCheck(None, None, BAD_LENGTH)
    span = find_span(source.text, proposed.quote)
    if span is None:
        return EventCheck(None, None, NOT_FOUND)
    record = _record(context, proposed, source, span)
    if isinstance(record, str):
        return EventCheck(None, span, record)
    known = known_event(context.kb.events(record.shock_class), record)
    if isinstance(known, str):
        return EventCheck(None, span, known)
    return EventCheck(known or record, span, None)


def _evidence(
    context: RunContext, slot: Slot, source: Source, check: EventCheck, quote: str, model: str
) -> Evidence:
    span = check.span or (-1, -1)
    result = VerifierResult.PARTIAL if check.record is not None else VerifierResult.FAILED
    claim = Claim(
        claim_id=claim_id(source.document.doc_id, span, slot.slot_id, quote),
        doc_id=source.document.doc_id,
        span_start=span[0],
        span_end=span[1],
        quote=quote[: MAX_QUOTE_CHARS * 2],
        slot_kind=SlotKind.ANALOGUE_SET,
        subject_id=context.working_spec().shock.target_id,
        unit=ClaimUnit.TEXT,
        extractor_model=model,
        verifier_result=result,
        created_at=context.clock.now(),
    )
    return scored_evidence(claim, source.document)


def _report(context: RunContext, error: RippleError) -> None:
    context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))


async def _source(context: RunContext, url: str) -> Source | None:
    try:
        page = await context.store().read(url, fallback=False)
    except RippleError as error:
        _report(context, error)
        return None
    document = page.document
    meta = await context.store().filing_meta(document)
    return Source(document, page.text, meta, page.extracted_by)


def source_refusal(context: RunContext, source: Source) -> str | None:
    if source.extracted_by is not None:
        return PROVIDER_TEXT
    return as_of_cut(context).refusal(source.document, source.meta)


def _stored_event(context: RunContext, record: EventRecord) -> EventRecord | None:
    known = {e.event_id: e for e in context.kb.events(record.shock_class)}
    if record.event_id in known:
        return known[record.event_id]
    try:
        return context.kb.add_event(record)
    except RippleError as error:
        _report(context, error)
        return None


def _with_events(slot: Slot, added: list[EventRecord], evidence: list[Evidence]) -> Slot:
    current = slot.analogues.event_ids if slot.analogues is not None else []
    ids = [*current, *(e.event_id for e in added if e.event_id not in current)]
    linked = [*slot.evidence_ids, *(e.evidence_id for e in evidence)]
    return slot.model_copy(
        update={
            "analogues": AnalogueSet(event_ids=ids),
            "confidence": max(slot.confidence, min(1.0, len(ids) / FULL_SET)),
            "n_eff": float(len(ids)),
            "evidence_ids": list(dict.fromkeys(linked)),
        }
    )


async def _one(
    context: RunContext, slot: Slot, proposed: ProposedEvent, model: str
) -> tuple[EventRecord, Evidence] | None:
    source = await _source(context, proposed.source_url)
    if source is None:
        return None
    refused = source_refusal(context, source)
    check = EventCheck(None, None, refused) if refused else check_event(context, proposed, source)
    stored = _stored_event(context, check.record) if check.record is not None else None
    if check.record is not None and stored is None:
        check = EventCheck(None, check.span, "the event could not be stored")
    evidence = _evidence(context, slot, source, check, proposed.quote, model)
    if stored is not None:
        evidence = stored_evidence(context.kb, evidence)
    context.log.emit(
        EvidenceAdded(
            slot_id=slot.slot_id,
            evidence=evidence,
            accepted=stored is not None,
            reason=check.reason,
        )
    )
    return (stored, evidence) if stored is not None else None


type Outcome = tuple[EventRecord, Evidence]


async def check_analogues(
    context: RunContext, slot: Slot, findings: AnalogueFindings, sink: list[Outcome]
) -> None:
    for proposed in findings.events:
        outcome = await _one(context, slot, proposed, findings.model)
        if outcome is not None:
            sink.append(outcome)


def analogue_slot(slot: Slot, outcomes: list[Outcome]) -> tuple[Slot | None, list[EventRecord]]:
    added = list({record.event_id: record for record, _ in outcomes}.values())
    if not added:
        return None, []
    return _with_events(slot, added, [evidence for _, evidence in outcomes]), added


async def add_analogues(
    context: RunContext, slot: Slot, findings: AnalogueFindings
) -> tuple[Slot | None, list[EventRecord]]:
    outcomes: list[Outcome] = []
    await check_analogues(context, slot, findings, outcomes)
    return analogue_slot(slot, outcomes)
