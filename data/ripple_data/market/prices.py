from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import structlog

from ripple_contracts.enums import Calendar
from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Bar, Entity, EventReaction, EventRecord
from ripple_contracts.protocols import MarketDataSource
from ripple_data.kb.market import MarketStore
from ripple_data.market.factors import (
    FACTOR_SYMBOLS,
    PricePanel,
    calendar_for_symbol,
    closes_from_bars,
)
from ripple_data.market.reactions import compute_reactions
from ripple_data.seeding.models import SeedEvent

log = structlog.get_logger("ripple_data.prices")

SESSION_CLOSE = {
    Calendar.US: (time(16, 0), "America/New_York"),
    Calendar.TW: (time(13, 30), "Asia/Taipei"),
    Calendar.KR: (time(15, 30), "Asia/Seoul"),
    Calendar.JP: (time(15, 30), "Asia/Tokyo"),
}
SETTLE = timedelta(minutes=30)


def last_complete_day(calendar: Calendar, now: datetime) -> date:
    close, zone = SESSION_CLOSE[calendar]
    local = now.astimezone(ZoneInfo(zone))
    closed = datetime.combine(local.date(), close, ZoneInfo(zone)) + SETTLE
    return local.date() if local >= closed else local.date() - timedelta(days=1)


def complete_bars(bars: list[Bar], now: datetime) -> list[Bar]:
    limits = {c: last_complete_day(c, now) for c in SESSION_CLOSE}
    kept = [b for b in bars if b.day <= limits[calendar_for_symbol(b.symbol)]]
    if len(kept) < len(bars):
        log.info("in_progress_bars_dropped", count=len(bars) - len(kept))
    return kept


def price_symbols(entities: list[Entity], events: list[SeedEvent]) -> list[str]:
    symbols = {e.yf_symbol for e in entities}
    symbols |= {e.alt_yf_symbol for e in entities if e.alt_yf_symbol}
    symbols |= set(FACTOR_SYMBOLS)
    symbols |= {e.yf_symbol for e in events}
    return sorted(symbols)


def refresh_prices(
    store: MarketStore,
    source: MarketDataSource,
    symbols: list[str],
    span: tuple[date, date],
    force: bool,
    now: datetime | None = None,
) -> int:
    stored = set(store.symbols())
    if not force and set(symbols) <= stored:
        log.info("prices_cached", symbols=len(symbols))
        return 0
    bars = complete_bars(source.daily_bars(symbols, span[0], span[1]), now or datetime.now(UTC))
    if not bars:
        raise ExternalSourceError("the market data source returned no bars")
    missing = sorted(set(symbols) - {b.symbol for b in bars})
    if missing:
        log.warning("prices_missing", symbols=missing)
    return store.put_bars(bars, source.name)


def load_panel(store: MarketStore) -> PricePanel:
    bars = [bar for symbol in store.symbols() for bar in store.bars(symbol)]
    return PricePanel(closes_from_bars(bars))


class StoredReactions:
    def __init__(self, store: MarketStore) -> None:
        self._store = store
        self._key: tuple[int, str] | None = None
        self._panel = PricePanel({})

    def panel(self) -> PricePanel:
        key = self._store.fingerprint()
        if key != self._key:
            self._panel = load_panel(self._store)
            self._key = key
        return self._panel

    def __call__(self, event: EventRecord) -> list[EventReaction]:
        return compute_reactions(self.panel(), event)
