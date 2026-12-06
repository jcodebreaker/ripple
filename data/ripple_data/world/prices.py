from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import structlog

from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Bar
from ripple_contracts.protocols import MarketDataSource
from ripple_contracts.world import MARKET_SYMBOL, Catalogue
from ripple_data.kb.db import Database
from ripple_data.kb.market import MarketStore
from ripple_data.market.frames import FloatSeries
from ripple_data.market.prices import complete_bars
from ripple_data.world.files import PRICE_START
from ripple_data.world.panel import Floats, WorldPrices
from ripple_data.world.sessions import last_late_day, late_close

BATCH = 40

log = structlog.get_logger("ripple_data.world.prices")

__all__ = ["LoadReport", "MappingPrices", "StorePrices", "WorldPrices", "load_world_prices"]


class MappingPrices:
    def __init__(self, closes: Mapping[str, FloatSeries]) -> None:
        self._closes = dict(closes)

    @classmethod
    def from_arrays(
        cls, sessions: Sequence[date], closes: Mapping[str, Sequence[float] | Floats]
    ) -> "MappingPrices":
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in sessions])
        return cls(
            {
                s: pd.Series(np.asarray(v, dtype=np.float64), index=index, dtype="float64")
                for s, v in closes.items()
            }
        )

    def closes(self, symbol: str) -> FloatSeries | None:
        return self._closes.get(symbol)


class WorldStore:
    def __init__(self, path: Path) -> None:
        self.database = Database(path)
        self.market = MarketStore(self.database)

    def last_days(self) -> dict[str, date]:
        rows = self.database.execute(
            "SELECT symbol, MAX(day) FROM price_bar GROUP BY symbol"
        ).fetchall()
        return {str(r[0]): date.fromisoformat(str(r[1])) for r in rows}

    def close(self) -> None:
        self.database.close()


class StorePrices:
    def __init__(self, store: MarketStore) -> None:
        self._store = store

    def closes(self, symbol: str) -> FloatSeries | None:
        bars = self._store.bars(symbol)
        if not bars:
            return None
        return pd.Series(
            [b.adj_close for b in bars],
            index=pd.DatetimeIndex([pd.Timestamp(b.day) for b in bars]),
            dtype="float64",
        )


@dataclass(frozen=True)
class LoadReport:
    written: int
    missing: list[str] = field(default_factory=list)


def open_world_store(world_dir: Path) -> WorldStore:
    return WorldStore(world_dir / "prices.db")


def world_symbols(catalogue: Catalogue) -> list[str]:
    return sorted({r.symbol for r in catalogue.rows} | {MARKET_SYMBOL})


def world_complete_bars(bars: list[Bar], now: datetime) -> list[Bar]:
    late_limit = last_late_day(now)
    kept = [b for b in complete_bars(bars, now) if not late_close(b.symbol) or b.day <= late_limit]
    return kept


def _starts(
    store: WorldStore, symbols: Sequence[str], as_of: date, refresh: bool
) -> dict[date, list[str]]:
    last = {} if refresh else store.last_days()
    groups: dict[date, list[str]] = defaultdict(list)
    for symbol in sorted(set(symbols)):
        start = last[symbol] + timedelta(days=1) if symbol in last else PRICE_START
        if start <= as_of:
            groups[start].append(symbol)
    return dict(groups)


def load_world_prices(
    store: WorldStore,
    source: MarketDataSource,
    symbols: Sequence[str],
    as_of: date,
    refresh: bool = False,
    now: datetime | None = None,
) -> LoadReport:
    moment = now or datetime.now(UTC)
    written = 0
    failed: set[str] = set()
    for start, group in sorted(_starts(store, symbols, as_of, refresh).items()):
        for i in range(0, len(group), BATCH):
            batch = group[i : i + BATCH]
            try:
                bars = world_complete_bars(source.daily_bars(batch, start, as_of), moment)
            except ExternalSourceError as error:
                log.warning("world_batch_failed", first=batch[0], reason=str(error))
                failed |= set(batch)
                continue
            kept = [b for b in bars if start <= b.day <= as_of]
            if kept:
                written += store.market.put_bars(kept, source.name)
    stored = set(store.last_days())
    missing = sorted(failed | {s for s in symbols if s not in stored})
    log.info("world_prices_loaded", written=written, missing=len(missing))
    return LoadReport(written=written, missing=missing)
