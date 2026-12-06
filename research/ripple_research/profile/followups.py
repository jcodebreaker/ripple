from datetime import date, datetime

import structlog

from ripple_contracts.enums import FactBasis, ProfileState, SlotKind
from ripple_contracts.models import Entity, FilingMeta
from ripple_contracts.profile import FilingRef, ProfileFact, ProfileStatus, Registrant
from ripple_research.profile.agreements import Agreement, agreements
from ripple_research.profile.counterparties import Scan
from ripple_research.profile.facts import (
    CODE_TEMPLATE,
    Read,
    Reading,
    Source,
    Subject,
    quoted,
    read_fact,
    scoped,
)
from ripple_research.profile.links import (
    AGREEMENT_KEY,
    CUSTOMER_KEY,
    Relinked,
    Scope,
    relink,
    relink_agreements,
)
from ripple_research.profile.reconcile import SAME_VALUE
from ripple_research.profile.refresh import (
    BuildReport,
    figure_reads,
    known_aliases,
    latest_annual,
    structured_reads,
)
from ripple_research.profile.templates import endings
from ripple_research.profile.write import ProfileServices, store_read
from ripple_research.profile.xbrl import QUARTER_DAYS
from ripple_research.verify.filing import (
    ANNUAL_FORMS,
    CURRENT,
    CURRENT_FORMS,
    NO_META,
    QUARTERLY,
    QUARTERLY_FORMS,
    fiscal_end,
    source_problem,
)
from ripple_research.verify.tie import fiscal_label

AGREEMENT_ITEMS = frozenset({"1.01", "1.02"})
QUARTER_DAYS_AVERAGE = 91.3
FIRST_QUARTER_MIN_DAYS = 45
LAST_QUARTER = 3
YEAR_END_DAYS = 28
NO_QUARTER = "the fiscal quarter could not be placed against the fiscal year end"
SUBSIDIARY_AGREEMENT = "named through a subsidiary in a material agreement"
NO_STORED = "no stored figure for this period, so the amendment changes nothing"
NO_YEAR_END = "the fiscal year end could not be read"
MAX_FAILURES = 3
log = structlog.get_logger("ripple_research.profile")


def _on(day: date, year: int) -> date:
    return date(year, day.month, min(day.day, YEAR_END_DAYS))


def fiscal_quarter(quarter_end: date, year_end: date) -> str | None:
    for year in (quarter_end.year, quarter_end.year + 1):
        ends = _on(year_end, year)
        days = (ends - quarter_end).days
        if days > FIRST_QUARTER_MIN_DAYS:
            quarter = 4 - round(days / QUARTER_DAYS_AVERAGE)
            if not 1 <= quarter <= LAST_QUARTER:
                return None
            return f"FY{fiscal_label(ends)}-Q{quarter}"
    return None


def _form(filing: FilingRef) -> str:
    return filing.form_type.strip().upper()


def _period(filing: FilingRef) -> str | None:
    end = filing.period_of_report
    return None if end is None else f"FY{fiscal_label(end)}"


def _stored_figures(
    services: ProfileServices, owner_id: str, period: str
) -> dict[str, ProfileFact]:
    return {
        f.fact_id: f
        for f in services.store.facts(owner_id)
        if f.period == period and f.value is not None
    }


def pending(services: ProfileServices, owner: Entity, registrant: Registrant) -> list[FilingRef]:
    annual = latest_annual(registrant)
    if annual is None:
        return []
    seen = services.store.seen_filings(owner.entity_id)
    found: list[FilingRef] = []
    for filing in sorted(registrant.filings, key=lambda f: (f.filed, f.accession)):
        if filing.accession in seen or filing.accession == annual.accession:
            continue
        form = _form(filing)
        after = filing.filed >= annual.filed
        if (form in QUARTERLY_FORMS and after) or (
            form in CURRENT_FORMS and after and AGREEMENT_ITEMS & set(filing.items)
        ):
            found.append(filing)
        elif form in ANNUAL_FORMS and form.endswith("/A"):
            period = _period(filing)
            if period is not None and _stored_figures(services, owner.entity_id, period):
                found.append(filing)
    return found


def _year_end(registrant: Registrant, before: date) -> date | None:
    ends = [
        f.period_of_report
        for f in registrant.filings
        if _form(f) in ANNUAL_FORMS
        and f.period_of_report is not None
        and f.period_of_report < before
    ]
    return max(ends) if ends else None


def _record(report: BuildReport, relinked: Relinked, written: int, filing: FilingRef) -> None:
    report.facts_written += written
    report.edges_changed += relinked.changed
    report.queued += relinked.queued
    report.accession = filing.accession


def _scan(services: ProfileServices, owner: Entity, meta: FilingMeta | None) -> Scan:
    universe = services.kb.list_entities()
    return Scan(owner, universe, known_aliases(services, universe, []), meta)


async def read_quarterly(
    services: ProfileServices, owner: Entity, filing: FilingRef, registrant: Registrant
) -> BuildReport:
    report = BuildReport(owner.entity_id)
    meta = await services.filings.filing_meta(filing.url)
    problem = source_problem(meta, owner, QUARTERLY)
    quarter_end = (meta.period_of_report if meta else None) or filing.period_of_report
    year_end = _year_end(registrant, quarter_end) if quarter_end else None
    label = fiscal_quarter(quarter_end, year_end) if quarter_end and year_end else None
    if problem is not None or quarter_end is None or label is None:
        report.note = problem or NO_QUARTER
        return report
    document, text = await services.filings.fetch(filing.url)
    services.kb.add_document(document, text)
    primary = Source(document, text, owner.entity_id, label, filing.filed, filing.accession)
    documents = await services.index.filing_documents(filing.url)
    scan = _scan(services, owner, meta)
    window = (quarter_end, QUARTER_DAYS)
    reads = await structured_reads(services, primary, documents, scan, window)
    written = [f for r in reads if (f := store_read(services, r, filing.accession)) is not None]
    restated = frozenset(f.fact_id for f in written) if _form(filing).endswith("/A") else None
    found = endings(text, scan.aliases, owner.entity_id)
    scope = Scope(scoped(primary, CUSTOMER_KEY), restated)
    _record(report, relink(services, owner, found, primary, meta, scope), len(written), filing)
    return report


def _agreement_read(source: Source, scan: Scan, agreement: Agreement, now: datetime) -> Read:
    party = next(e for e in scan.universe if e.entity_id == agreement.entity_id)
    key = f"{AGREEMENT_KEY}{agreement.relation}"
    subject = Subject(SlotKind.PROFILE_COUNTERPARTY, key, party.name, party.entity_id)
    claim = quoted(source, subject, agreement.span, CODE_TEMPLATE)
    via = SUBSIDIARY_AGREEMENT if agreement.via_subsidiary else None
    return read_fact(source, subject, Reading(None, FactBasis.DISCLOSED, (claim,), via), now)


async def read_current(services: ProfileServices, owner: Entity, filing: FilingRef) -> BuildReport:
    report = BuildReport(owner.entity_id)
    meta = await services.filings.filing_meta(filing.url)
    problem = source_problem(meta, owner, CURRENT)
    if problem is not None:
        report.note = problem
        return report
    document, text = await services.filings.fetch(filing.url)
    services.kb.add_document(document, text)
    period = f"{filing.filed:%Y-%m}"
    primary = Source(document, text, owner.entity_id, period, filing.filed, filing.accession)
    scan = _scan(services, owner, meta)
    entered, ended = agreements(text, scan.aliases, owner.entity_id)
    reads = [_agreement_read(primary, scan, a, services.now()) for a in entered]
    written = [f for r in reads if (f := store_read(services, r, filing.accession)) is not None]
    found = endings(text, scan.aliases, owner.entity_id)
    facts = [r.fact for r in reads]
    relinked = relink_agreements(services, owner, facts, ended, found, primary)
    _record(report, relinked, len(written), filing)
    return report


async def read_amendment(
    services: ProfileServices, owner: Entity, filing: FilingRef
) -> BuildReport:
    report = BuildReport(owner.entity_id)
    meta = await services.filings.filing_meta(filing.url)
    problem = source_problem(meta, owner)
    if problem is not None:
        report.note = problem
        return report
    document, text = await services.filings.fetch(filing.url)
    year_end = fiscal_end(meta, text)
    if year_end is None:
        report.note = NO_YEAR_END
        return report
    services.kb.add_document(document, text)
    period = f"FY{fiscal_label(year_end)}"
    stored = _stored_figures(services, owner.entity_id, period)
    primary = Source(document, text, owner.entity_id, period, filing.filed, filing.accession)
    documents = await services.index.filing_documents(filing.url)
    scan = _scan(services, owner, meta)
    reads = await figure_reads(services, primary, documents, scan, year_end)
    changed = [
        r
        for r in reads
        if r.fact.fact_id in stored
        and abs((r.fact.value or 0.0) - (stored[r.fact.fact_id].value or 0.0)) > SAME_VALUE
    ]
    written = [f for r in changed if (f := store_read(services, r, filing.accession)) is not None]
    report.note = None if stored else NO_STORED
    scope = Scope(restated=frozenset(f.fact_id for f in written))
    _record(report, relink(services, owner, [], primary, meta, scope), len(written), filing)
    return report


async def _read(
    services: ProfileServices, owner: Entity, filing: FilingRef, registrant: Registrant
) -> BuildReport:
    form = _form(filing)
    if form in QUARTERLY_FORMS:
        return await read_quarterly(services, owner, filing, registrant)
    if form in CURRENT_FORMS:
        return await read_current(services, owner, filing)
    return await read_amendment(services, owner, filing)


def _failed(services: ProfileServices, owner: Entity, filing: FilingRef, reason: str) -> str:
    status = services.store.status(owner.entity_id) or ProfileStatus(
        entity_id=owner.entity_id, state=ProfileState.NEVER_BUILT
    )
    count = status.failed_filings.get(filing.accession, 0) + 1
    failures = {**status.failed_filings, filing.accession: count}
    note = f"{filing.form_type} {filing.accession} could not be read ({count}): {reason}"
    if count >= MAX_FAILURES:
        services.store.mark_filing_seen(owner.entity_id, filing.accession, services.now())
        note = f"gave up on {filing.form_type} {filing.accession} after {count} failures: {reason}"
    services.store.set_status(status.model_copy(update={"failed_filings": failures}))
    log.warning("profile_followup_failed", entity_id=owner.entity_id, note=note)
    return note


async def read_pending(
    services: ProfileServices, owner: Entity, registrant: Registrant
) -> list[BuildReport]:
    reports: list[BuildReport] = []
    for filing in pending(services, owner, registrant):
        try:
            report = await _read(services, owner, filing, registrant)
        except Exception as error:  # noqa: BLE001
            note = _failed(services, owner, filing, str(error) or type(error).__name__)
            reports.append(BuildReport(owner.entity_id, filing.accession, note=note))
            continue
        if report.note != NO_META:
            services.store.mark_filing_seen(owner.entity_id, filing.accession, services.now())
        reports.append(report)
    return reports
