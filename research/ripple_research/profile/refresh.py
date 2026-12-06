import asyncio
from dataclasses import dataclass, field
from datetime import date

from ripple_contracts.enums import ProfileState, SlotKind
from ripple_contracts.models import Entity, FilingMeta
from ripple_contracts.names import AliasEntry, profile_aliases, seed_aliases
from ripple_contracts.profile import FilingDocumentRef, FilingRef, ProfileStatus, Registrant
from ripple_research.profile.counterparties import Scan, counterparty_reads
from ripple_research.profile.facts import CODE_REGISTRY, Read, Source, Subject, curated_fact
from ripple_research.profile.links import relink
from ripple_research.profile.shares import share_reads
from ripple_research.profile.structured import (
    alias_reads,
    customer_reads,
    segment_reads,
    subsidiary_reads,
)
from ripple_research.profile.templates import endings
from ripple_research.profile.write import ProfileServices, store_fact, store_read
from ripple_research.profile.xbrl import YEAR_DAYS, instance_facts
from ripple_research.verify.filing import ANNUAL_FORMS, fiscal_end, source_problem
from ripple_research.verify.tie import fiscal_label

SEED_DAY = date(2026, 12, 4)
NO_FILINGS = "no SEC filings: figures are not available in a form we can verify"
NO_ANNUAL = "no annual report on EDGAR"
INSTANCE_TYPES = ("EX-101.INS", "XML")
EXHIBIT_TYPES = ("EX-21", "EX-8")
SENTENCE_KINDS = (SlotKind.PROFILE_SEGMENT, SlotKind.PROFILE_GEO)


@dataclass
class BuildReport:
    entity_id: str
    accession: str | None = None
    facts_written: int = 0
    edges_changed: list[str] = field(default_factory=list)
    queued: list[str] = field(default_factory=list)
    note: str | None = None


def _covers(filing: FilingRef) -> date:
    return filing.period_of_report or filing.filed


def latest_annual(registrant: Registrant) -> FilingRef | None:
    annual = [f for f in registrant.filings if f.form_type.upper() in ANNUAL_FORMS]
    if not annual:
        return None
    newest = max(_covers(f) for f in annual)
    same = [f for f in annual if _covers(f) == newest]
    return max(same, key=lambda f: (not f.form_type.upper().endswith("/A"), f.filed, f.accession))


def _pick(documents: list[FilingDocumentRef], types: tuple[str, ...]) -> FilingDocumentRef | None:
    for document in documents:
        kind = document.document_type.upper()
        typed = any(kind.startswith(t) for t in types)
        if typed and (kind != "XML" or document.url.endswith("_htm.xml")):
            return document
    return None


def known_aliases(
    services: ProfileServices, universe: list[Entity], reads: list[Read]
) -> list[AliasEntry]:
    stored = services.store.facts(None)
    return [*seed_aliases(universe), *profile_aliases([*stored, *(r.fact for r in reads)])]


async def _structure(
    services: ProfileServices, primary: Source, documents: list[FilingDocumentRef], owner: Entity
) -> list[Read]:
    exhibit = _pick(documents, EXHIBIT_TYPES)
    reads: list[Read] = []
    if exhibit is not None:
        reads += subsidiary_reads(
            await _source_like(services, exhibit.url, primary), services.now()
        )
    names = [owner.name, owner.short_name, *owner.aliases]
    subsidiaries = [r.fact.object_name or "" for r in reads]
    universe = services.kb.list_entities()
    aliases = known_aliases(services, universe, reads)
    reads += alias_reads(primary, names, subsidiaries, aliases, services.now())
    return reads


async def _source_like(services: ProfileServices, url: str, primary: Source) -> Source:
    document, text = await services.filings.fetch(url)
    services.kb.add_document(document, text)
    return Source(
        document, text, primary.owner_id, primary.period, primary.valid_from, primary.trigger
    )


async def structured_reads(
    services: ProfileServices,
    primary: Source,
    documents: list[FilingDocumentRef],
    scan: Scan,
    window: tuple[date, tuple[int, int]],
) -> list[Read]:
    instance = _pick(documents, INSTANCE_TYPES)
    if instance is None:
        return []
    source = await _source_like(services, instance.url, primary)
    facts = await asyncio.to_thread(instance_facts, source.text, window[0], window[1])
    now = services.now()
    return [*segment_reads(source, facts, now), *customer_reads(source, facts, scan.aliases, now)]


async def figure_reads(
    services: ProfileServices,
    primary: Source,
    documents: list[FilingDocumentRef],
    scan: Scan,
    year_end: date,
) -> list[Read]:
    reads = await structured_reads(services, primary, documents, scan, (year_end, YEAR_DAYS))
    tagged = {r.fact.kind for r in reads}
    missing = frozenset(k for k in SENTENCE_KINDS if k not in tagged)
    reads += share_reads(primary, year_end, missing, services.now())
    reads += counterparty_reads(primary, scan, services.now())
    kept: dict[str, Read] = {}
    for read in reads:
        kept.setdefault(read.fact.fact_id, read)
    return list(kept.values())


def _sector(services: ProfileServices, owner: Entity, registrant: Registrant, day: date) -> int:
    now = services.now()
    facts = [
        curated_fact(
            owner.entity_id,
            Subject(SlotKind.PROFILE_SECTOR, "role_class", owner.role_class.value),
            SEED_DAY,
            now,
            "seed role class",
        )
    ]
    if registrant.sic:
        label = f"{registrant.sic} {registrant.sic_description or ''}".strip()
        subject = Subject(SlotKind.PROFILE_SECTOR, "sic", label)
        facts.append(curated_fact(owner.entity_id, subject, day, now, CODE_REGISTRY))
    return sum(store_fact(services, f, "registrant") is not None for f in facts)


def _status(
    services: ProfileServices, owner: Entity, report: BuildReport, period: str | None
) -> None:
    now = services.now()
    previous = services.store.status(owner.entity_id)
    built = report.accession is not None
    services.store.set_status(
        ProfileStatus(
            entity_id=owner.entity_id,
            state=ProfileState.FRESH if built else ProfileState.NEVER_BUILT,
            last_built_at=now if built else (previous.last_built_at if previous else None),
            last_checked_at=now,
            latest_annual_period=period or (previous.latest_annual_period if previous else None),
            latest_accession=report.accession or (previous.latest_accession if previous else None),
            pending_filings=0 if built else (previous.pending_filings if previous else 0),
            failed_filings=dict(previous.failed_filings) if previous else {},
            note=report.note,
        )
    )


async def _annual(
    services: ProfileServices, owner: Entity, filing: FilingRef, report: BuildReport
) -> str | None:
    meta: FilingMeta | None = await services.filings.filing_meta(filing.url)
    document, text = await services.filings.fetch(filing.url)
    problem = source_problem(meta, owner)
    year_end = fiscal_end(meta, text)
    if problem is not None or year_end is None:
        report.note = problem or "the fiscal year end could not be read"
        return None
    services.kb.add_document(document, text)
    period = f"FY{fiscal_label(year_end)}"
    primary = Source(document, text, owner.entity_id, period, filing.filed, filing.accession)
    documents = await services.index.filing_documents(filing.url)
    reads = await _structure(services, primary, documents, owner)
    universe = services.kb.list_entities()
    scan = Scan(owner, universe, known_aliases(services, universe, reads), meta)
    reads += await figure_reads(services, primary, documents, scan, year_end)
    written = [f for r in reads if (f := store_read(services, r, filing.accession)) is not None]
    report.facts_written += len(written)
    found = endings(text, scan.aliases, owner.entity_id)
    relinked = relink(services, owner, found, primary, meta)
    report.edges_changed += relinked.changed
    report.queued += relinked.queued
    report.accession = filing.accession
    return period


async def build_profile(
    services: ProfileServices, entity_id: str, force: bool = False
) -> BuildReport:
    owner = services.kb.get_entity(entity_id)
    report = BuildReport(entity_id)
    if owner.cik is None:
        report.note = NO_FILINGS
        _status(services, owner, report, None)
        return report
    registrant = await services.index.registrant(owner.cik)
    filing = latest_annual(registrant)
    report.facts_written += _sector(
        services, owner, registrant, filing.filed if filing else services.now().date()
    )
    status = services.store.status(entity_id)
    period = None
    if filing is None:
        report.note = NO_ANNUAL
    elif force or status is None or status.latest_accession != filing.accession:
        period = await _annual(services, owner, filing, report)
    else:
        report.accession = filing.accession
    if filing is not None and report.accession == filing.accession:
        services.store.mark_filing_seen(entity_id, filing.accession, services.now())
    _status(services, owner, report, period)
    return report
