import asyncio
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ripple_contracts.enums import AgentRole, AgentState
from ripple_contracts.errors import RippleError
from ripple_contracts.models import Document, Entity, EvidenceAdded, FilingMeta, RunError
from ripple_research.agents.common import agent_request
from ripple_research.agents.runner import AgentTask, run_agent, status
from ripple_research.concurrency import Job, run_together
from ripple_research.errors import error_code
from ripple_research.roles import EXTRACTION_CONCURRENCY, MAX_EXTRACTION_WINDOWS
from ripple_research.schemas import ExtractedClaims, Lead
from ripple_research.slotref import slot_entity_ids
from ripple_research.slots.pools import stored_evidence
from ripple_research.state.context import RunContext
from ripple_research.state.documents import StoredPage
from ripple_research.text.names import document_filers
from ripple_research.text.windows import extraction_windows
from ripple_research.verify.as_of import AFTER_AS_OF_CODE, as_of_cut
from ripple_research.verify.claims import Checked, ClaimInput, check_claim, target_slot
from ripple_research.verify.filing import registrants


@dataclass(frozen=True)
class DocumentJob:
    url: str
    slot_ids: tuple[str, ...]
    hints: tuple[str, ...]


def group_leads(leads: Iterable[Lead]) -> list[DocumentJob]:
    slots: dict[str, list[str]] = {}
    hints: dict[str, list[str]] = {}
    for lead in leads:
        if lead.slot_id not in slots.setdefault(lead.url, []):
            slots[lead.url].append(lead.slot_id)
        if lead.section_hint and lead.section_hint not in hints.setdefault(lead.url, []):
            hints[lead.url].append(lead.section_hint)
    return [DocumentJob(u, tuple(s), tuple(hints.get(u, []))) for u, s in slots.items()]


class WindowCounter:
    def __init__(
        self, limit: int = MAX_EXTRACTION_WINDOWS, concurrency: int = EXTRACTION_CONCURRENCY
    ) -> None:
        self.limit = limit
        self.used = 0
        self.gate = asyncio.Semaphore(concurrency)

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def _job_entities(context: RunContext, job: DocumentJob) -> list[Entity]:
    slots = context.slots()
    hub = context.working_spec().shock.target_id
    ids = {i for s in job.slot_ids if s in slots for i in slot_entity_ids(slots[s], hub)}
    return [context.entity(i) for i in sorted(ids)]


def extractor_brief(context: RunContext, slot_ids: Sequence[str], window: str) -> str:
    slots = context.slots()
    lines = ["Slots:"]
    lines.extend(f"- {s} ({slots[s].kind}): {slots[s].label}" for s in slot_ids if s in slots)
    return "\n".join(lines) + "\n\n<document_window>\n" + window + "\n</document_window>"


async def _fetch(context: RunContext, url: str) -> StoredPage | None:
    try:
        return await context.store().read(url, as_of=as_of_cut(context).as_of)
    except RippleError as error:
        context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))
        return None


def charge_read(context: RunContext, round_no: int, job: DocumentJob, page: StoredPage) -> None:
    if page.cost_usd <= 0:
        return
    key = f"{page.document.sha256[:16]}:read"
    task = AgentTask(AgentRole.EXTRACTOR, round_no, key, job.slot_ids)
    detail = "Paid for the search provider's extract of an unreadable page"
    context.log.emit(status(task, AgentState.DONE, detail, page.cost_usd))


@dataclass(frozen=True)
class Extracted:
    job: DocumentJob
    document: Document
    text: str
    claims: ExtractedClaims
    model: str
    meta: FilingMeta | None


def _check_all(context: RunContext, found: Extracted) -> list[Checked]:
    slots = context.slots()
    universe = context.kb.list_entities()
    hub = context.working_spec().shock.target_id
    checked: list[Checked] = []
    for claim in found.claims.claims:
        slot = target_slot(claim, slots)
        if slot is None or claim.slot_id not in found.job.slot_ids:
            continue
        item = ClaimInput(
            claim, slot, found.document, found.text, hub, universe, found.model, found.meta
        )
        result = check_claim(item, context.clock.now())
        evidence = (
            stored_evidence(context.kb, result.evidence) if result.accepted else result.evidence
        )
        result = Checked(result.slot_id, evidence, result.accepted, result.reason)
        context.log.emit(
            EvidenceAdded(
                slot_id=result.slot_id,
                evidence=result.evidence,
                accepted=result.accepted,
                reason=result.reason,
            )
        )
        checked.append(result)
    return checked


async def extract_job(
    context: RunContext,
    round_no: int,
    job: DocumentJob,
    counter: WindowCounter,
    sink: list[Checked],
) -> None:
    found = await _fetch(context, job.url)
    if found is None:
        return
    charge_read(context, round_no, job, found)
    document, text = found.document, found.text
    meta = await context.store().filing_meta(document)
    late = as_of_cut(context).refusal(document, meta)
    if late is not None:
        context.log.emit(RunError(code=AFTER_AS_OF_CODE, message=late, recoverable=True))
        return
    entities = _job_entities(context, job)
    filers = registrants(meta, entities) if meta else document_filers(document, entities)
    for index, window in enumerate(extraction_windows(text, entities, filers, job.hints)):
        if not counter.take():
            break
        key = f"{document.sha256[:16]}:{index}"
        task = AgentTask(AgentRole.EXTRACTOR, round_no, key, job.slot_ids)
        brief = extractor_brief(context, job.slot_ids, window)
        request = agent_request(context, task, "extractor", brief, ExtractedClaims, ())
        async with counter.gate:
            output = await run_agent(context, task, request)
        if output is not None:
            extracted = Extracted(job, document, text, output.output, output.model, meta)
            sink.extend(_check_all(context, extracted))


async def extract_leads(
    context: RunContext, round_no: int, leads: list[Lead], sink: list[Checked]
) -> None:
    counter = WindowCounter()

    def job(item: DocumentJob) -> Job:
        async def run() -> None:
            await extract_job(context, round_no, item, counter, sink)

        return run

    await run_together([job(j) for j in group_leads(leads)])
