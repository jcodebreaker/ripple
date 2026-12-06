import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd
import structlog

from ripple_contracts.world import (
    HORIZON_SESSIONS,
    MARKET_SYMBOL,
    MIN_OWN_SESSIONS,
    Basis,
    Catalogue,
    CatalogueKind,
    CatalogueRow,
    Channel,
    ChannelPrior,
    Horizon,
    Residual,
    Sensitivity,
    Shrinkage,
)
from ripple_data.market.returns import pair_with_previous
from ripple_data.world.moves import beta_on, channels, contiguous_swing, orthogonal, positive
from ripple_data.world.panel import Floats, WorldPanel

WINDOW_SESSIONS = 500
MIN_SESSIONS = 60
FACTOR_COVERAGE = 0.95
PRIOR_SESSIONS = 50.0
MIN_DF = 3.0
MAX_DF = 30.0
RESIDUAL_FLOOR = 1e-8

log = structlog.get_logger("ripple_data.world.sensitivity")


@dataclass(frozen=True)
class Factors:
    sessions: pd.DatetimeIndex
    columns: list[Channel]
    values: Floats


@dataclass(frozen=True)
class Fit:
    coefficients: dict[Channel, float]
    residual: Residual


def factor_frame(panel: WorldPanel, symbols: Mapping[Channel, str]) -> Factors:
    sessions = panel.us_sessions[-WINDOW_SESSIONS:]
    m = panel.returns(MARKET_SYMBOL)[-WINDOW_SESSIONS:]
    columns: list[Channel] = []
    values: list[Floats] = []
    for channel in channels():
        if channel not in symbols:
            continue
        y = panel.returns(symbols[channel])[-WINDOW_SESSIONS:]
        if (np.isfinite(y) & np.isfinite(m)).sum() < FACTOR_COVERAGE * len(y):
            continue
        beta = beta_on(y, m) if orthogonal(channel) else 0.0
        if beta is None:
            continue
        columns.append(channel)
        values.append(y - beta * m)
    stacked = np.column_stack(values) if values else np.empty((len(sessions), 0))
    return Factors(sessions=sessions, columns=columns, values=stacked)


def _local(factors: Factors, sessions: pd.DatetimeIndex) -> Floats:
    paired = [
        pair_with_previous(pd.Series(factors.values[:, j], index=factors.sessions), sessions)
        for j in range(len(factors.columns))
    ]
    return np.column_stack([p.to_numpy(dtype=np.float64) for p in paired])


def student_t(residuals: Floats, parameters: int) -> Residual:
    n = len(residuals)
    sd = math.sqrt(float(np.dot(residuals, residuals)) / max(n - parameters, 1))
    if sd < RESIDUAL_FLOOR:
        return Residual(scale=RESIDUAL_FLOOR, df=MAX_DF)
    second = float(np.mean(residuals**2))
    excess = float(np.mean(residuals**4)) / (second * second) - 3.0
    df = MAX_DF if excess <= 6.0 / (MAX_DF - 4.0) else min(MAX_DF, max(MIN_DF, 4.0 + 6.0 / excess))
    return Residual(scale=max(sd * math.sqrt((df - 2.0) / df), RESIDUAL_FLOOR), df=df)


def ridge(
    y: Floats, x: Floats, columns: list[Channel], prior: Mapping[Channel, float] | None
) -> Floats:
    yc = y - y.mean()
    xc = x - x.mean(axis=0)
    gram = xc.T @ xc
    moment = xc.T @ yc
    if prior is not None:
        penalty = np.diag(PRIOR_SESSIONS * np.mean(xc**2, axis=0))
        target = np.array([prior.get(c, 0.0) for c in columns])
        gram = gram + penalty
        moment = moment + penalty @ target
    solution: Floats = np.linalg.lstsq(gram, moment, rcond=None)[0]
    return solution


def _solve(
    y: Floats, x: Floats, columns: list[Channel], prior: Mapping[Channel, float] | None
) -> Fit:
    beta = ridge(y, x, columns, prior)
    fitted = (y - y.mean()) - (x - x.mean(axis=0)) @ beta
    return Fit(
        coefficients={c: float(b) for c, b in zip(columns, beta, strict=True)},
        residual=student_t(fitted, len(columns) + 1),
    )


def _swing(y: Floats) -> dict[Horizon, float] | None:
    swing: dict[Horizon, float] = {}
    for h, n in HORIZON_SESSIONS.items():
        found = contiguous_swing(y, n)
        if found is None:
            return None
        swing[h] = found
    return swing


def _sensitivity(
    row: CatalogueRow,
    basis: Basis,
    fit: Fit,
    days: tuple[pd.Timestamp, pd.Timestamp],
    n: int,
    shrinkage: Shrinkage,
    swing: dict[Horizon, float],
) -> Sensitivity:
    return Sensitivity(
        target_id=row.target_id,
        basis=basis,
        coefficients=fit.coefficients,
        window_start=days[0].date(),
        window_end=days[1].date(),
        n_sessions=n,
        shrinkage=shrinkage,
        residual=fit.residual,
        swing=positive(swing),
    )


def target_sensitivity(
    panel: WorldPanel, row: CatalogueRow, factors: Factors, sector: Sensitivity | None
) -> Sensitivity | None:
    sessions = panel.sessions_of(row.symbol)[-WINDOW_SESSIONS:]
    if len(sessions) == 0 or not panel.has(row.symbol):
        return None
    y = panel.returns(row.symbol)[-WINDOW_SESSIONS:]
    x = factors.values if panel.is_us(row.symbol) else _local(factors, sessions)
    keep = np.isfinite(y) & np.isfinite(x).all(axis=1)
    n = int(keep.sum())
    swing = _swing(y) if n >= MIN_SESSIONS else None
    if swing is None:
        return None
    used = sessions[keep]
    days = (used[0], used[-1])
    none = Shrinkage(toward=None, ridge_lambda=0.0)
    if n >= MIN_OWN_SESSIONS:
        prior = sector.coefficients if sector is not None else None
        fit = _solve(y[keep], x[keep], factors.columns, prior)
        if prior is None:
            return _sensitivity(row, Basis.OWN, fit, days, n, none, swing)
        shrink = Shrinkage(toward=row.sector, ridge_lambda=PRIOR_SESSIONS / n)
        return _sensitivity(row, Basis.OWN, fit, days, n, shrink, swing)
    if sector is not None:
        b = np.array([sector.coefficients.get(c, 0.0) for c in factors.columns])
        fitted = y[keep] - y[keep].mean() - (x[keep] - x[keep].mean(axis=0)) @ b
        fit = Fit(dict(sector.coefficients), student_t(fitted, 1))
        shrink = Shrinkage(toward=row.sector, ridge_lambda=0.0)
        return _sensitivity(row, Basis.SECTOR, fit, days, n, shrink, swing)
    market = factors.columns.index(Channel.EQUITY_RISK)
    fit = _solve(y[keep], x[keep][:, [market]], [Channel.EQUITY_RISK], None)
    return _sensitivity(row, Basis.MARKET, fit, days, n, none, swing)


def _safe(
    panel: WorldPanel, row: CatalogueRow, factors: Factors, sector: Sensitivity | None
) -> Sensitivity | None:
    try:
        return target_sensitivity(panel, row, factors, sector)
    except (np.linalg.LinAlgError, ValueError) as error:
        log.warning("sensitivity_skipped", target=row.target_id, reason=str(error))
        return None


def sensitivities(
    panel: WorldPanel, catalogue: Catalogue, priors: Mapping[Channel, ChannelPrior]
) -> list[Sensitivity]:
    factors = factor_frame(panel, {c: p.symbol for c, p in priors.items()})
    if Channel.EQUITY_RISK not in factors.columns:
        return []
    found: dict[str, Sensitivity] = {}
    for row in catalogue.rows:
        if row.kind is CatalogueKind.SECTOR_FUND and (s := _safe(panel, row, factors, None)):
            found[row.target_id] = s
    for row in catalogue.rows:
        if row.kind is CatalogueKind.SECTOR_FUND:
            continue
        sector = found.get(row.sector) if row.sector is not None else None
        own_sector = sector if sector is not None and sector.basis is Basis.OWN else None
        if (s := _safe(panel, row, factors, own_sector)) is not None:
            found[row.target_id] = s
    return [found[k] for k in sorted(found)]
