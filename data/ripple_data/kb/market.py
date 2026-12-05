import json
from datetime import date

from ripple_contracts.dists import Point
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import PIPELINE_VERSION, Bar, MarketState, ModelParam
from ripple_data.kb.db import Database
from ripple_data.kb.rows import market_state_from, param_from

THEME_VOL_PARAM = "theme_vol_daily"


class MarketStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def put_bars(self, bars: list[Bar], source: str) -> int:
        with self._db.transaction():
            self._db.executemany(
                "INSERT OR REPLACE INTO price_bar VALUES (?,?,?,?,?,?)",
                [
                    (b.symbol, b.day.isoformat(), b.close, b.adj_close, b.volume, source)
                    for b in bars
                ],
            )
        return len(bars)

    def bars(self, symbol: str) -> list[Bar]:
        rows = self._db.execute(
            "SELECT symbol, day, close, adj_close, volume FROM price_bar WHERE symbol = ? "
            "ORDER BY day",
            (symbol,),
        ).fetchall()
        return [
            Bar(
                symbol=r["symbol"],
                day=date.fromisoformat(r["day"]),
                close=r["close"],
                adj_close=r["adj_close"],
                volume=r["volume"],
            )
            for r in rows
        ]

    def symbols(self) -> list[str]:
        rows = self._db.execute("SELECT DISTINCT symbol FROM price_bar ORDER BY symbol")
        return [str(r[0]) for r in rows]

    def fingerprint(self) -> tuple[int, str]:
        row = self._db.execute("SELECT COUNT(*), COALESCE(MAX(day), '') FROM price_bar").fetchone()
        return int(row[0]), str(row[1])

    def put_state(self, state: MarketState) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO market_state VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                state.entity_id,
                state.as_of.isoformat(),
                state.last_close,
                state.mcap_usd,
                state.vol_ewma_annual,
                state.idio_vol_daily,
                state.beta_market,
                state.beta_theme,
                state.implied_vol_annual,
                state.iv_source.value,
                state.price_source,
            ),
        )

    def market_state(self, entity_ids: list[str]) -> list[MarketState]:
        found: dict[str, MarketState] = {}
        with self._db.snapshot():
            for entity_id in entity_ids:
                row = self._db.execute(
                    "SELECT * FROM market_state WHERE entity_id = ? ORDER BY as_of DESC LIMIT 1",
                    (entity_id,),
                ).fetchone()
                if row is not None:
                    found[entity_id] = market_state_from(row)
        missing = [k for k in entity_ids if k not in found]
        if missing:
            raise NotFoundError(f"no market state for {', '.join(missing)}")
        return [found[k] for k in entity_ids]

    def put_param(self, param: ModelParam, fitted_at: str) -> None:
        self.put_params([param], fitted_at)

    def put_params(self, params: list[ModelParam], fitted_at: str) -> None:
        rows = [
            (
                param.name,
                param.pipeline_version,
                param.dist.kind.value,
                json.dumps(param.dist.params.model_dump(), sort_keys=True),
                param.source.value,
                param.n_obs,
                param.note,
                fitted_at,
            )
            for param in params
        ]
        with self._db.transaction():
            self._db.executemany(
                "INSERT OR REPLACE INTO model_param VALUES (?,?,?,?,?,?,?,?)", rows
            )

    def model_params(self) -> list[ModelParam]:
        rows = self._db.execute(
            "SELECT * FROM model_param WHERE pipeline_version = ? ORDER BY name",
            (PIPELINE_VERSION,),
        ).fetchall()
        return [param_from(r) for r in rows]

    def theme_vol_daily(self) -> float:
        for param in self.model_params():
            if param.name == THEME_VOL_PARAM and isinstance(param.dist, Point):
                return param.dist.params.value
        raise NotFoundError("theme volatility has not been fitted; run ripple-data build")
