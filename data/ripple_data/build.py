from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import structlog

from ripple_contracts.dists import Point, PointParams
from ripple_contracts.enums import DistKind, ParamSource
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import PIPELINE_VERSION, Entity, ModelParam
from ripple_contracts.protocols import MarketDataSource
from ripple_contracts.settings import Settings
from ripple_data.errors import InsufficientHistoryError
from ripple_data.factory import open_sqlite_kb
from ripple_data.kb.market import THEME_VOL_PARAM
from ripple_data.kb.store import SqliteKB
from ripple_data.market.factors import PricePanel
from ripple_data.market.prices import StoredReactions, price_symbols, refresh_prices
from ripple_data.market.state import compute_market_state, theme_vol_daily
from ripple_data.seeding.files import SeedFiles
from ripple_data.seeding.load import SeedCounts, load_seed
from ripple_data.seeding.models import SeedEvent

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"
EVENT_HISTORY_DAYS = 730

log = structlog.get_logger("ripple_data.build")


@dataclass
class BuildSummary:
    seed: SeedCounts
    bars_written: int = 0
    market_states: int = 0
    events_with_reactions: int = 0
    skipped: list[str] = field(default_factory=list)


def _previous_mcap(kb: SqliteKB, entity: Entity) -> float | None:
    try:
        return kb.market.market_state([entity.entity_id])[0].mcap_usd
    except NotFoundError:
        return None


def write_market_states(
    kb: SqliteKB, panel: PricePanel, source: MarketDataSource | None, summary: BuildSummary
) -> None:
    for entity in kb.list_entities():
        mcap = source.market_cap_usd(entity.yf_symbol) if source else None
        if mcap is None:
            mcap = _previous_mcap(kb, entity)
        try:
            kb.market.put_state(compute_market_state(panel, entity, mcap))
            summary.market_states += 1
        except InsufficientHistoryError as error:
            summary.skipped.append(f"market state {entity.entity_id}: {error}")


def write_theme_vol(kb: SqliteKB, panel: PricePanel, summary: BuildSummary) -> None:
    try:
        value = theme_vol_daily(panel)
    except InsufficientHistoryError as error:
        summary.skipped.append(f"theme volatility: {error}")
        return
    param = ModelParam(
        name=THEME_VOL_PARAM,
        dist=Point(kind=DistKind.POINT, params=PointParams(value=value)),
        source=ParamSource.FITTED,
        n_obs=int(panel.theme.notna().sum()),
        note="EWMA (lambda 0.94) daily standard deviation of the SOXX-vs-SPY abnormal return",
        pipeline_version=PIPELINE_VERSION,
    )
    kb.market.put_param(param, datetime.now(UTC).isoformat())


def price_span(settings: Settings, events: list[SeedEvent]) -> tuple[date, date]:
    start = date.fromisoformat(settings.price_start)
    if events:
        earliest = min(e.event_date for e in events) - timedelta(days=EVENT_HISTORY_DAYS)
        start = min(start, earliest)
    return start, date.today() + timedelta(days=1)


def run_build(
    settings: Settings,
    *,
    source: MarketDataSource | None,
    refresh: bool,
    seed_dir: Path = SEED_DIR,
) -> BuildSummary:
    files = SeedFiles(seed_dir)
    kb = open_sqlite_kb(settings)
    try:
        bars = 0
        if source is not None:
            events = files.events()
            symbols = price_symbols(files.entities(), events)
            bars = refresh_prices(kb.market, source, symbols, price_span(settings, events), refresh)
        reactions = StoredReactions(kb.market)
        kb.event_store.reactions = reactions
        summary = BuildSummary(seed=load_seed(kb, files), bars_written=bars)
        panel = reactions.panel()
        write_market_states(kb, panel, source, summary)
        write_theme_vol(kb, panel, summary)
        summary.events_with_reactions = sum(
            1
            for shock in {e.shock_class for e in files.events()}
            for e in kb.events(shock)
            if e.reactions
        )
    finally:
        kb.close()
    log.info("build_done", **{k: v for k, v in summary.__dict__.items() if k != "seed"})
    return summary
