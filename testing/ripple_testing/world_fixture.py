import hashlib
import math
from datetime import UTC, date, datetime
from functools import cache

from ripple_contracts.models import Assumption, AssumptionOption
from ripple_contracts.world import (
    CHANNEL_YARDSTICKS,
    DEFAULT_RECORD_RULE,
    HORIZON_SESSIONS,
    MARKET_SYMBOL,
    W_MAP_SHA256,
    W_MAP_VERSION,
    AnalogueEvent,
    Basis,
    Catalogue,
    CatalogueRow,
    Channel,
    ChannelJudgement,
    ChannelMove,
    ChannelPrior,
    ChannelReach,
    Contrasts,
    EntityRecord,
    EventLibrary,
    EventType,
    Horizon,
    Horizons,
    PositiveHorizons,
    RecordEntry,
    RecordRule,
    Region,
    Residual,
    Ring,
    Scope,
    SelectionKept,
    SelectionLeftOut,
    SelectionReason,
    SelectionReport,
    Sensitivity,
    Shrinkage,
    VersionKind,
    VersionRef,
    WorldEvent,
    WorldSpec,
    WorldTarget,
    feature_mismatches,
    match_weight,
    neutral_judgement,
    record_weight,
    with_event_id,
    with_world_hash,
)
from ripple_testing.world_fakes import (
    FAKE_AS_OF,
    PANEL_START,
    fake_catalogue,
    fake_library,
    fake_planted,
)
from ripple_testing.world_prices import (
    TARGET_VOL,
    FloatArray,
    SyntheticPanel,
    business_days,
    synthetic_panel,
)

FIXTURE_EVENT = "us_iran_conflict"
FIXTURE_SEED = 20261204
FIXTURE_RUN_ID = "run_world_fixture"
FIXTURE_CREATED_AT = datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
FIXTURE_REGISTRY_VERSION = "fake-world-registry-1"
SENSITIVITY_SESSIONS = 500
RIDGE_LAMBDA = 0.5
RESIDUAL_DF = 5.0
NEWS_SD = 1.5
SIGNIFICANT = 10
DECIMALS = 10
WEIGHT_SIGNIFICANT = 12
KEPT_IDS = (
    "idx_nasdaq100",
    "idx_nyse",
    "idx_russell2000",
    "idx_sp500",
    "idx_vix",
    "ind_airlines",
    "sec_energy",
    "sec_industrials",
    "stk_aegis_systems",
    "stk_harbor_petroleum",
    "stk_meridian_bank",
    "stk_northwind_air",
    "stk_silica_logic",
    "yd_brent",
    "yd_defence",
    "yd_gold",
    "yd_shipping",
    "yd_us10y",
)
NAMED_IDS = frozenset({"idx_sp500"})
CONFLICT_REACH = {
    Channel.OIL: ChannelReach.YES,
    Channel.GOLD_HAVEN: ChannelReach.YES,
    Channel.EQUITY_RISK: ChannelReach.YES,
    Channel.DEFENCE: ChannelReach.YES,
    Channel.SHIPPING: ChannelReach.YES,
    Channel.RATES: ChannelReach.POSSIBLE,
    Channel.DOLLAR: ChannelReach.POSSIBLE,
    Channel.CREDIT: ChannelReach.POSSIBLE,
}
YOURS = {
    "intensity": "limited",
    "duration": "weeks",
    "chokepoint": "threatened",
    "us_role": "direct",
}
ESCALATION = {
    "intensity": "sustained",
    "duration": "months",
    "chokepoint": "closed",
    "us_role": "direct",
}
DE_ESCALATION = {
    "intensity": "limited",
    "duration": "days",
    "chokepoint": "none",
    "us_role": "direct",
}


@cache
def fixture_panel() -> SyntheticPanel:
    return synthetic_panel(fake_planted(), business_days(PANEL_START, FAKE_AS_OF), FIXTURE_SEED)


def _option_labels(values: list[str]) -> list[AssumptionOption]:
    return [AssumptionOption(value=v, label=v.replace("_", " ").capitalize()) for v in values]


def _assumption(key: str, value: str, values: list[str]) -> Assumption:
    label = key.replace("_", " ").capitalize()
    return Assumption(key=key, label=label, options=_option_labels(values), value=value)


def us_iran_event() -> WorldEvent:
    versions = [
        VersionRef(
            version_id="de_escalation",
            kind=VersionKind.DE_ESCALATION,
            name="Quick de-escalation",
            sentence="Strikes stop within days and shipping is not threatened.",
            features=DE_ESCALATION,
        ),
        VersionRef(
            version_id="escalation",
            kind=VersionKind.ESCALATION,
            name="Sustained conflict, strait closed",
            sentence="Fighting lasts for months and the strait closes to shipping.",
            features=ESCALATION,
        ),
        VersionRef(
            version_id="yours",
            kind=VersionKind.YOURS,
            name="Limited strikes, shipping threatened",
            sentence="Limited strikes over weeks with direct US involvement.",
            features=YOURS,
        ),
    ]
    assumptions = [
        _assumption("event_type", EventType.ARMED_CONFLICT.value, [EventType.ARMED_CONFLICT.value]),
        _assumption("intensity", "limited", ["limited", "sustained", "wide"]),
        _assumption("duration", "weeks", ["days", "weeks", "months"]),
        _assumption("chokepoint", "threatened", ["none", "threatened", "closed"]),
        _assumption("us_role", "direct", ["none", "support", "direct"]),
        _assumption("contrasts", Contrasts.BOTH.value, [c.value for c in Contrasts]),
        _assumption("scope", Scope.STANDARD.value, [s.value for s in Scope]),
        _assumption("focus", "whole_market", ["whole_market"]),
    ]
    event = WorldEvent(
        event_id="",
        event_type=EventType.ARMED_CONFLICT,
        actors=["IR", "US"],
        region=Region.GULF,
        features=YOURS,
        question="What happens to markets if the US and Iran go to war?",
        title="United States and Iran conflict",
        scope_hint=Scope.STANDARD,
        named_targets=sorted(NAMED_IDS),
        versions=versions,
        assumptions=assumptions,
        as_of=FAKE_AS_OF,
    )
    return with_event_id(event)


def _r(value: float) -> float:
    return float(f"{round(value, DECIMALS):.{SIGNIFICANT}g}") + 0.0


def _weight(value: float) -> float:
    return float(f"{value:.{WEIGHT_SIGNIFICANT}g}")


def _horizons(values: dict[Horizon, float]) -> Horizons:
    return Horizons(
        h1=_r(values[Horizon.H1]), h5=_r(values[Horizon.H5]), h20=_r(values[Horizon.H20])
    )


def _positive(values: dict[Horizon, float]) -> PositiveHorizons:
    h1, h5, h20 = (_r(values[h]) for h in (Horizon.H1, Horizon.H5, Horizon.H20))
    return PositiveHorizons(h1=h1, h5=h5, h20=h20)


def _swing(panel: SyntheticPanel, series: FloatArray, end: date) -> PositiveHorizons:
    return _positive(
        {h: panel.swing(series, end, n, SENSITIVITY_SESSIONS) for h, n in HORIZON_SESSIONS.items()}
    )


def _sums(panel: SyntheticPanel, series: FloatArray, first: date) -> dict[Horizon, float]:
    return {h: panel.window_sum(series, first, n) for h, n in HORIZON_SESSIONS.items()}


def _window_end(panel: SyntheticPanel, first: date) -> date:
    return panel.sessions[panel.position(first) + HORIZON_SESSIONS[Horizon.H20] - 1]


def prior_symbol(channel: Channel) -> str:
    return CHANNEL_YARDSTICKS[channel][0]


def _yardstick(channel: Channel, event: AnalogueEvent) -> str | None:
    symbol = prior_symbol(channel)
    return symbol if symbol in event.yardsticks_available else None


def channel_series(panel: SyntheticPanel, channel: Channel, end: date) -> FloatArray:
    return panel.orthogonal(prior_symbol(channel), end, SENSITIVITY_SESSIONS)


def channel_moves(panel: SyntheticPanel, library: EventLibrary) -> list[ChannelMove]:
    moves = []
    for event in library.events:
        first = event.first_session
        before = panel.sessions[panel.position(first) - 1]
        for channel in sorted(Channel, key=lambda c: c.value):
            symbol = _yardstick(channel, event)
            if symbol is None:
                continue
            series = channel_series(panel, channel, before)
            swing = _swing(panel, series, before)
            raw = _sums(panel, series, first)
            moves.append(
                ChannelMove(
                    event_id=event.event_id,
                    channel=channel,
                    symbol=symbol,
                    move=_horizons({h: raw[h] / swing.at(h) for h in Horizon}),
                    end_session=_window_end(panel, first),
                )
            )
    return moves


def channel_priors(panel: SyntheticPanel, as_of: date) -> list[ChannelPrior]:
    zero = Horizons(h1=0.0, h5=0.0, h20=0.0)
    spread = PositiveHorizons(h1=NEWS_SD, h5=NEWS_SD, h20=NEWS_SD)
    return [
        ChannelPrior(
            channel=channel,
            symbol=prior_symbol(channel),
            swing=_swing(panel, channel_series(panel, channel, as_of), as_of),
            news_mean=zero,
            news_sd=spread,
            n_days=len(panel.sessions),
        )
        for channel in sorted(Channel, key=lambda c: c.value)
    ]


def _coefficients(row: CatalogueRow) -> dict[Channel, float]:
    planted = fake_planted()
    if row.symbol in planted.exposures:
        return dict(planted.exposures[row.symbol])
    coefficients = {Channel.EQUITY_RISK: planted.yardstick_betas[row.symbol]}
    if row.yardstick_for is not None and row.yardstick_for is not Channel.EQUITY_RISK:
        primary = CHANNEL_YARDSTICKS[row.yardstick_for][0] == row.symbol
        coefficients[row.yardstick_for] = 1.0 if primary else 0.0
    return coefficients


def fake_sensitivity(panel: SyntheticPanel, row: CatalogueRow, as_of: date) -> Sensitivity:
    end = panel.position(as_of)
    return Sensitivity(
        target_id=row.target_id,
        basis=Basis.OWN,
        coefficients=_coefficients(row),
        window_start=panel.sessions[end - SENSITIVITY_SESSIONS + 1],
        window_end=as_of,
        n_sessions=SENSITIVITY_SESSIONS,
        shrinkage=Shrinkage(toward=row.sector, ridge_lambda=RIDGE_LAMBDA),
        residual=Residual(scale=TARGET_VOL, df=RESIDUAL_DF),
        swing=_swing(panel, panel.changes(row.symbol), as_of),
    )


def entity_record(panel: SyntheticPanel, row: CatalogueRow, library: EventLibrary) -> EntityRecord:
    plain = row.ring is Ring.MARKET or row.yardstick_for is Channel.RATES
    market = panel.changes(MARKET_SYMBOL)
    entries = []
    for event in library.events:
        first = event.first_session
        own = _sums(panel, panel.changes(row.symbol), first)
        base = _sums(panel, market, first)
        move = {h: own[h] if plain else own[h] - base[h] for h in Horizon}
        entries.append(
            RecordEntry(
                event_id=event.event_id, move=_horizons(move), end_session=_window_end(panel, first)
            )
        )
    market_id = None if plain else "idx_sp500"
    return EntityRecord(target_id=row.target_id, market_id=market_id, entries=entries)


def _matches(
    version: VersionRef, event_type: EventType, library: EventLibrary, gamma: float
) -> dict[str, float]:
    return {
        e.event_id: match_weight(
            feature_mismatches(event_type, version.features, e.event_type, e.features), gamma
        )
        for e in library.events
    }


def _judgements(version_id: str) -> list[ChannelJudgement]:
    return [
        neutral_judgement(version_id, channel, CONFLICT_REACH.get(channel, ChannelReach.NO))
        for channel in sorted(Channel, key=lambda c: c.value)
    ]


def _score(target: WorldTarget, matches: dict[str, float]) -> tuple[float, float]:
    entries = target.record.entries
    total = math.fsum(matches[e.event_id] for e in entries)
    mean = math.fsum(matches[e.event_id] * e.move.h5 for e in entries) / total
    record_score = abs(mean) / target.sensitivity.swing.h5
    reached = [c for c, r in CONFLICT_REACH.items() if r is not ChannelReach.NO]
    exposure = math.fsum(abs(target.sensitivity.coefficients.get(c, 0.0)) for c in reached)
    return exposure, record_score


def _selection(
    targets: list[WorldTarget],
    left_out: list[CatalogueRow],
    considered: int,
    matches: dict[str, float],
) -> SelectionReport:
    kept = []
    for target in targets:
        channel_score, record_score = _score(target, matches)
        w = target.record_weight
        reason = SelectionReason.SCORE
        if target.row.ring is Ring.MARKET:
            reason = SelectionReason.MARKET_RING
        if target.target_id in NAMED_IDS:
            reason = SelectionReason.NAMED
        kept.append(
            SelectionKept(
                target_id=target.target_id,
                reason=reason,
                score=(1.0 - w) * channel_score + w * record_score,
                channel_score=channel_score,
                record_score=record_score,
                record_weight=w,
            )
        )
    out = [SelectionLeftOut(target_id=r.target_id, score=0.0) for r in left_out]
    return SelectionReport(
        considered=considered, budget_groups=10, budget_stocks=15, kept=kept, left_out=out
    )


def make_world_spec(
    event: WorldEvent,
    version_id: str,
    catalogue: Catalogue,
    library: EventLibrary,
    rule: RecordRule = DEFAULT_RECORD_RULE,
) -> WorldSpec:
    panel = fixture_panel()
    version = event.version(version_id)
    matches = _matches(version, event.event_type, library, rule.gamma)
    targets = []
    for target_id in KEPT_IDS:
        row = catalogue.row(target_id)
        record = entity_record(panel, row, library)
        weight = _weight(record_weight([matches[e.event_id] for e in record.entries], rule))
        sensitivity = fake_sensitivity(panel, row, event.as_of)
        targets.append(
            WorldTarget(row=row, sensitivity=sensitivity, record=record, record_weight=weight)
        )
    left_out = [r for r in catalogue.rows if r.target_id not in KEPT_IDS]
    spec = WorldSpec(
        spec_id=f"{FIXTURE_RUN_ID}:{version_id}:s1",
        spec_version=1,
        run_id=FIXTURE_RUN_ID,
        event=event,
        version=version,
        analogues=list(library.events),
        channel_moves=channel_moves(panel, library),
        channel_priors=channel_priors(panel, event.as_of),
        judgements=_judgements(version_id),
        targets=targets,
        record_rule=rule,
        catalogue_version=catalogue.catalogue_version,
        library_version=library.library_version,
        wmap_version=W_MAP_VERSION,
        wmap_sha256=W_MAP_SHA256,
        registry_version=FIXTURE_REGISTRY_VERSION,
        registry_sha256=hashlib.sha256(FIXTURE_REGISTRY_VERSION.encode()).hexdigest(),
        selection=_selection(targets, left_out, len(catalogue.rows), matches),
        pipeline_version="world-fixture-1",
        created_at=FIXTURE_CREATED_AT,
        input_hash="",
    )
    return with_world_hash(spec)


@cache
def us_iran_conflict_specs() -> tuple[WorldSpec, ...]:
    event = us_iran_event()
    catalogue, library = fake_catalogue(), fake_library()
    return tuple(make_world_spec(event, v.version_id, catalogue, library) for v in event.versions)


def _move(spec: WorldSpec, channel: Channel, event_id: str, horizon: Horizon) -> float:
    found = next(
        (m for m in spec.channel_moves if m.event_id == event_id and m.channel is channel), None
    )
    if found is None:
        return 0.0
    prior = next(p for p in spec.channel_priors if p.channel is channel)
    return found.move.at(horizon) * prior.swing.at(horizon)


def channel_estimate(spec: WorldSpec, target_id: str, event_id: str, horizon: Horizon) -> float:
    target = next(t for t in spec.targets if t.target_id == target_id)
    coefficients = target.sensitivity.coefficients
    return math.fsum(c * _move(spec, ch, event_id, horizon) for ch, c in coefficients.items())


def market_part(spec: WorldSpec, target_id: str, event_id: str, horizon: Horizon) -> float:
    target = next(t for t in spec.targets if t.target_id == target_id)
    beta = target.sensitivity.coefficients[Channel.EQUITY_RISK]
    return beta * _move(spec, Channel.EQUITY_RISK, event_id, horizon)
