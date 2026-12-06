import asyncio
from datetime import datetime, timedelta

import structlog

from ripple_contracts.enums import ChangeSubject, GraphOp, ProfileState, SlotKind
from ripple_contracts.profile import GraphChange, ProfileStatus, profile_state, version_key
from ripple_research.profile.facts import Subject, curated_fact
from ripple_research.profile.followups import read_pending
from ripple_research.profile.reconcile import PROFILE_RULE
from ripple_research.profile.refresh import (
    SEED_DAY,
    BuildReport,
    build_profile,
    latest_annual,
)
from ripple_research.profile.write import ProfileServices, store_fact

log = structlog.get_logger("ripple_research.profile")
RETRY_DELAY = timedelta(hours=6)


def _waiting(status: ProfileStatus | None, now: datetime) -> bool:
    if status is None or status.last_checked_at is None:
        return False
    built = status.last_built_at is not None and status.last_built_at >= status.last_checked_at
    return not built and now - status.last_checked_at < RETRY_DELAY


async def refresh_if_stale(
    services: ProfileServices, entity_id: str, stale_days: int, deadline_s: float
) -> BuildReport | None:
    status = services.store.status(entity_id)
    if profile_state(status, services.now(), stale_days) == ProfileState.FRESH:
        return None
    if status is not None and _waiting(status, services.now()):
        return BuildReport(entity_id, note=status.note or "the last refresh failed recently")
    try:
        return await asyncio.wait_for(build_profile(services, entity_id), deadline_s)
    except TimeoutError:
        reason = f"it took longer than {deadline_s:g} seconds"
    except Exception as error:  # noqa: BLE001
        reason = str(error) or type(error).__name__
    log.warning("profile_refresh_failed", entity_id=entity_id, error=reason)
    note = f"the profile was not refreshed: {reason}"
    _mark_checked(services, entity_id, note)
    return BuildReport(entity_id, note=note)


async def poll_filings(services: ProfileServices) -> list[BuildReport]:
    reports: list[BuildReport] = []
    for entity in services.kb.list_entities():
        if entity.cik is None:
            continue
        try:
            registrant = await services.index.registrant(entity.cik)
            annual = latest_annual(registrant)
            seen = services.store.seen_filings(entity.entity_id)
            if annual is not None and annual.accession not in seen:
                _mark_checked(services, entity.entity_id, pending=1)
                reports.append(await build_profile(services, entity.entity_id, force=True))
            else:
                _mark_checked(services, entity.entity_id)
            reports += await read_pending(services, entity, registrant)
        except Exception as error:  # noqa: BLE001
            reports.append(BuildReport(entity.entity_id, note=str(error) or type(error).__name__))
    return reports


def _mark_checked(
    services: ProfileServices, entity_id: str, note: str | None = None, pending: int | None = None
) -> None:
    status = services.store.status(entity_id) or ProfileStatus(
        entity_id=entity_id, state=ProfileState.NEVER_BUILT
    )
    update: dict[str, object] = {"last_checked_at": services.now()}
    if note is not None:
        update["note"] = note
    if pending is not None:
        update["pending_filings"] = pending
    services.store.set_status(status.model_copy(update=update))


def migrate_seed(services: ProfileServices) -> int:
    now = services.now()
    written = 0
    for entity in services.kb.list_entities():
        subject = Subject(SlotKind.PROFILE_SECTOR, "role_class", entity.role_class.value)
        fact = curated_fact(entity.entity_id, subject, SEED_DAY, now, "seed role class")
        written += store_fact(services, fact, "migration") is not None
    explained = {c.to_version for c in services.store.changes()}
    ids = [e.entity_id for e in services.kb.list_entities()]
    for edge in services.kb.edges_between(ids):
        if version_key(edge) in explained:
            continue
        services.store.append_change(
            GraphChange(
                at=now,
                subject_kind=ChangeSubject.EDGE,
                subject_id=edge.edge_id,
                op=GraphOp.MIGRATED,
                rule_id="M1",
                to_version=version_key(edge),
                trigger="migration",
                evidence_ids=list(edge.evidence_ids),
            )
        )
        written += 1
    return written


def verify_graph(services: ProfileServices) -> list[str]:
    problems: list[str] = []
    if not services.store.verify_changes():
        problems.append("the change log's hash chain is broken")
    changes = services.store.changes()
    explained = {c.to_version for c in changes}
    notes = {(c.subject_id, c.note) for c in changes if c.subject_kind == ChangeSubject.EDGE}
    ids = [e.entity_id for e in services.kb.list_entities()]
    for edge in services.kb.edges_between(ids):
        derivation = edge.derivation or ""
        if PROFILE_RULE.match(derivation) is None or version_key(edge) in explained:
            continue
        if (edge.edge_id, derivation) not in notes:
            problems.append(f"edge version {version_key(edge)} has no change record")
    for fact in services.store.facts(None):
        if version_key(fact) not in explained:
            problems.append(f"fact version {version_key(fact)} has no change record")
    return problems
