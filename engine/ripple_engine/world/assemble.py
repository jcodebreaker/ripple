from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from pydantic import ValidationError

from ripple_contracts.sessions import next_session, session_on_or_after
from ripple_contracts.world import (
    HORIZON_SESSIONS,
    W_MAP_SHA256,
    W_MAP_VERSION,
    AnalogueEvent,
    Catalogue,
    Channel,
    ChannelJudgement,
    ChannelMove,
    EntityRecord,
    EventLibrary,
    ExposureFactRef,
    Horizon,
    VersionRef,
    WorldEvent,
    WorldSpec,
    WorldTables,
    WorldTarget,
    feature_mismatches,
    library_sha256,
    match_weight,
    neutral_judgement,
    with_world_hash,
)
from ripple_engine.errors import InvalidSpecError, NoAnalogueError
from ripple_engine.world.registry import SHIPPED_WORLD_REGISTRY, WorldRegistry
from ripple_engine.world.select import (
    RowScore,
    expected_channel_moves,
    row_score,
    select_targets,
)

SPEC_VERSION = 1
MAX_TABLES_AGE_DAYS = 7


@dataclass(frozen=True)
class WorldAssembly:
    specs: tuple[WorldSpec, ...]
    without_data: tuple[str, ...]
    analogue_ids: tuple[str, ...]


@dataclass(frozen=True)
class _Cut:
    as_of: date
    strictly_before: date | None

    def keeps(self, end: date) -> bool:
        before = self.strictly_before is None or end < self.strictly_before
        return end <= self.as_of and before


def analogue_window_end(first_session: date) -> date:
    day = session_on_or_after(first_session)
    for _ in range(HORIZON_SESSIONS[Horizon.H20] - 1):
        day = next_session(day)
    return day


def _check_inputs(
    event: WorldEvent,
    catalogue: Catalogue,
    library: EventLibrary,
    tables: WorldTables,
    exclude_event: str | None,
    strictly_before: date | None,
) -> None:
    if tables.as_of > event.as_of:
        raise InvalidSpecError("the tables were built after the event's as-of day")
    if strictly_before is not None and tables.as_of >= strictly_before:
        raise InvalidSpecError("the tables must be built before the strictly-before day")
    replay = strictly_before is not None or exclude_event is not None
    if not replay and (event.as_of - tables.as_of).days > MAX_TABLES_AGE_DAYS:
        raise InvalidSpecError("the tables are more than a week older than the as-of day")
    if tables.catalogue_version != catalogue.catalogue_version:
        raise InvalidSpecError("the tables were built from another catalogue")
    if tables.library_version != library.library_version:
        raise InvalidSpecError("the tables were built from another event library")
    if tables.library_sha256 != library_sha256(library):
        raise InvalidSpecError("the tables were built from another copy of the event library")
    if exclude_event is not None and exclude_event not in {e.event_id for e in library.events}:
        raise InvalidSpecError(f"cannot leave out an event the library lacks: {exclude_event}")


def _history(
    library: EventLibrary, tables: WorldTables, cut: _Cut, exclude_event: str | None
) -> tuple[list[AnalogueEvent], list[ChannelMove]]:
    events = [e for e in library.events if e.event_id != exclude_event]
    ids = {e.event_id for e in events}
    moves = [m for m in tables.channel_moves if m.event_id in ids and cut.keeps(m.end_session)]
    moved = {m.event_id for m in moves}
    analogues = [
        e for e in events if e.event_id in moved and cut.keeps(analogue_window_end(e.first_session))
    ]
    if not analogues:
        raise NoAnalogueError("no analogue event's whole window ended before the as-of day")
    kept = {a.event_id for a in analogues}
    return analogues, [m for m in moves if m.event_id in kept]


def _record(record: EntityRecord, analogue_ids: set[str], cut: _Cut) -> EntityRecord:
    entries = [e for e in record.entries if e.event_id in analogue_ids and cut.keeps(e.end_session)]
    return record.model_copy(update={"entries": entries})


def _matches(
    event: WorldEvent, version: VersionRef, analogues: Sequence[AnalogueEvent], gamma: float
) -> dict[str, float]:
    return {
        a.event_id: match_weight(
            feature_mismatches(event.event_type, version.features, a.event_type, a.features),
            gamma,
        )
        for a in analogues
    }


def _judgements(
    event: WorldEvent,
    version: VersionRef,
    given: Mapping[str, Sequence[ChannelJudgement]],
    registry: WorldRegistry,
) -> list[ChannelJudgement]:
    found = given.get(version.version_id)
    if found is not None:
        return sorted(found, key=lambda j: j.channel.value)
    reach = registry.default_reach(event.event_type)
    return [neutral_judgement(version.version_id, c, r) for c, r in reach.items()]


def assemble_world(
    event: WorldEvent,
    catalogue: Catalogue,
    library: EventLibrary,
    tables: WorldTables,
    *,
    run_id: str,
    created_at: datetime,
    pipeline_version: str,
    judgements: Mapping[str, Sequence[ChannelJudgement]] | None = None,
    exposure_facts: Sequence[ExposureFactRef] = (),
    exclude_event: str | None = None,
    strictly_before: date | None = None,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
) -> WorldAssembly:
    _check_inputs(event, catalogue, library, tables, exclude_event, strictly_before)
    given = dict(judgements or {})
    stray = sorted(set(given) - {v.version_id for v in event.versions})
    if stray:
        raise InvalidSpecError(f"judgements for versions the event lacks: {stray}")
    cut = _Cut(event.as_of, strictly_before)
    analogues, moves = _history(library, tables, cut, exclude_event)
    analogue_ids = {a.event_id for a in analogues}
    priors = tables.preferred_priors()
    if [p.channel for p in priors] != sorted(Channel, key=lambda c: c.value):
        raise InvalidSpecError("the tables lack a channel prior for some channel")
    by_channel = {p.channel: p for p in priors}
    sensitivities = {s.target_id: s for s in tables.sensitivities}
    records = {r.target_id: _record(r, analogue_ids, cut) for r in tables.records}
    missing = set(tables.without_prices)
    rows = {
        r.target_id: r
        for r in catalogue.rows
        if r.target_id in sensitivities and r.target_id in records and r.target_id not in missing
    }
    without_data = tuple(r.target_id for r in catalogue.rows if r.target_id not in rows)
    unusable = sorted(set(event.named_targets) & set(without_data))
    if unusable:
        raise InvalidSpecError(f"named targets without prices or sensitivity: {unusable}")
    rule = registry.record_rule
    plans: list[tuple[VersionRef, list[ChannelJudgement], dict[str, RowScore]]] = []
    for version in event.versions:
        matches = _matches(event, version, analogues, rule.gamma)
        judged = _judgements(event, version, given, registry)
        expected = expected_channel_moves(matches, moves, by_channel, judged, registry.prior_events)
        scores = {t: row_score(sensitivities[t], records[t], matches, expected, rule) for t in rows}
        plans.append((version, judged, scores))
    reports = select_targets(
        catalogue, [s for _, _, s in plans], event.scope_hint, event.named_targets, exposure_facts
    )
    specs = []
    for (version, judged, scores), report in zip(plans, reports, strict=True):
        targets = [
            WorldTarget(
                row=rows[k.target_id],
                sensitivity=sensitivities[k.target_id],
                record=records[k.target_id],
                record_weight=scores[k.target_id].record_weight,
            )
            for k in report.kept
        ]
        try:
            spec = WorldSpec(
                spec_id=f"{run_id}:{version.version_id}:s{SPEC_VERSION}",
                spec_version=SPEC_VERSION,
                run_id=run_id,
                event=event,
                version=version,
                analogues=analogues,
                channel_moves=moves,
                channel_priors=priors,
                judgements=judged,
                targets=targets,
                record_rule=rule,
                catalogue_version=catalogue.catalogue_version,
                library_version=library.library_version,
                wmap_version=W_MAP_VERSION,
                wmap_sha256=W_MAP_SHA256,
                registry_version=registry.registry_version,
                registry_sha256=registry.sha256,
                selection=report,
                pipeline_version=pipeline_version,
                created_at=created_at,
                input_hash="",
            )
        except ValidationError as error:
            raise InvalidSpecError(f"the assembled world spec is not valid: {error}") from error
        specs.append(with_world_hash(spec))
    return WorldAssembly(
        specs=tuple(specs),
        without_data=without_data,
        analogue_ids=tuple(a.event_id for a in analogues),
    )
