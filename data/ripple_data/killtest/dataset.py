import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from ripple_contracts.enums import Calendar
from ripple_contracts.models import Entity
from ripple_data.errors import InsufficientHistoryError
from ripple_data.killtest.models import DayObs, HubDay
from ripple_data.market.factors import PricePanel
from ripple_data.market.frames import BoolSeries, FloatSeries
from ripple_data.market.returns import MAX_PAIR_GAP_DAYS, MIN_OBS, ewma_std

START = date(2022, 1, 3)
REGISTERED = date(2026, 12, 4)
THRESHOLD = 3.0
DEVELOPMENT_DAYS = 40
MIN_NAMES = 25
WAIT_SESSIONS = 5
MACRO_SIGMAS = 2.0
PERCENT = 100.0

type Candidate = tuple[float, str, date]


@dataclass(frozen=True)
class DaySets:
    threshold: float
    development: list[Candidate]
    holdout: list[Candidate]
    forward: list[Candidate]


@dataclass(frozen=True)
class Observed:
    days: list[DayObs]
    thin: int
    long_gaps: int


@dataclass(frozen=True)
class NameSeries:
    calendar: Calendar
    ar: FloatSeries
    beta_theme: FloatSeries
    theta: FloatSeries
    close: FloatSeries


def _series(panel: PricePanel, entity: Entity, us_adjusted: bool) -> NameSeries | None:
    try:
        if us_adjusted:
            model = panel.us_market_model(entity.yf_symbol, entity.calendar)
        else:
            model = panel.model(entity.yf_symbol, entity.calendar)
    except InsufficientHistoryError:
        return None
    close = panel.close(entity.yf_symbol).reindex(model.ar.index).astype("float64")
    return NameSeries(
        entity.calendar, model.ar * PERCENT, model.beta_theme, model.theta * PERCENT, close
    )


def _value(series: FloatSeries, position: int) -> float:
    if position < 0 or position >= len(series):
        return math.nan
    return float(series.iloc[position])


def _traded(series: NameSeries, position: int) -> bool:
    return not math.isnan(_value(series.close, position))


def _has_bars(series: NameSeries, stamp: pd.Timestamp) -> bool:
    index = pd.DatetimeIndex(series.close.index)
    p = int(index.searchsorted(stamp))
    if p == 0 or not _traded(series, p - 1):
        return True
    if p < len(index) and index[p] != stamp:
        return series.calendar != Calendar.US
    if p == len(index) or not _traded(series, p):
        return False
    return series.calendar == Calendar.US or _traded(series, p + 1)


def _by_date(found: list[Candidate]) -> list[Candidate]:
    return sorted(found, key=lambda c: c[2])


class HubDayBuilder:
    def __init__(
        self, panel: PricePanel, entities: list[Entity], earnings: dict[str, list[date]]
    ) -> None:
        self.panel = panel
        hubs = {e.entity_id for e in entities if e.is_hub}
        self.hub_series = {
            e.entity_id: s for e in entities if e.is_hub and (s := _series(panel, e, False))
        }
        self.names = {e.entity_id: s for e in entities if (s := _series(panel, e, True))}
        self.hubs = sorted(h for h in hubs if h in self.hub_series)
        self.all_hubs = frozenset(hubs)
        self.us_index = pd.DatetimeIndex(panel.calendar(Calendar.US))
        self.earnings = {hub: self._earnings_sessions(days) for hub, days in earnings.items()}
        self._sigmas: dict[str, FloatSeries] = {}

    def _earnings_sessions(self, filed: list[date]) -> set[date]:
        sessions: set[date] = set()
        for day in filed:
            position = int(self.us_index.searchsorted(pd.Timestamp(day), side="right"))
            sessions.add(day)
            if position < len(self.us_index):
                sessions.add(pd.Timestamp(self.us_index[position]).date())
        return sessions

    def scores(self, hub: str) -> FloatSeries:
        ar = self.hub_series[hub].ar
        sigma = ewma_std(ar).shift(1)
        enough = ar.notna().cumsum().shift(1) >= MIN_OBS
        return (ar.abs() / sigma).where(enough & (sigma > 0))

    def macro_days(self) -> BoolSeries:
        spy = self.panel.spy
        return spy.abs() >= MACRO_SIGMAS * ewma_std(spy).shift(1)

    def candidates(self, threshold: float) -> list[Candidate]:
        macro = self.macro_days()
        best: dict[date, tuple[float, str]] = {}
        for hub in self.hubs:
            score = self.scores(hub)
            keep = (score >= threshold) & ~macro.reindex(score.index, fill_value=False)
            kept = score[keep]
            for stamp, value in zip(pd.DatetimeIndex(kept.index), kept.to_numpy(), strict=True):
                day = stamp.date()
                if day >= START and (day not in best or float(value) > best[day][0]):
                    best[day] = (float(value), hub)
        return sorted(((v, h, d) for d, (v, h) in best.items()), key=lambda c: (-c[0], c[2]))

    def day_sets(self, threshold: float = THRESHOLD) -> DaySets:
        found = self.candidates(threshold)
        registered = [c for c in found if c[2] < REGISTERED]
        return DaySets(
            threshold=threshold,
            development=_by_date(registered[:DEVELOPMENT_DAYS]),
            holdout=_by_date(registered[DEVELOPMENT_DAYS:]),
            forward=_by_date([c for c in found if c[2] > REGISTERED]),
        )

    def observe_all(self, candidates: list[Candidate]) -> Observed:
        days: list[DayObs] = []
        thin = 0
        gaps = 0
        for score, hub, day in candidates:
            observed, long_gaps = self.observe(hub, day, score)
            if len(observed.names) < MIN_NAMES:
                thin += 1
                continue
            days.append(observed)
            gaps += long_gaps
        return Observed(days, thin, gaps)

    def excluded(self, hub: str, day: date) -> set[str]:
        busy = {h for h in self.all_hubs if day in self.earnings.get(h, set())}
        return busy | {hub}

    def observe(self, hub: str, day: date, score: float) -> tuple[DayObs, int]:
        stamp = pd.Timestamp(day)
        hub_day = HubDay(
            hub=hub,
            day=day,
            score=score,
            ar_hub=float(self.hub_series[hub].ar.loc[stamp]),
            theta=float(self.panel.theme.loc[stamp]) * PERCENT,
            earnings=day in self.earnings.get(hub, set()),
        )
        skip = self.excluded(hub, day)
        rows = [(n, self._target(s, stamp)) for n, s in sorted(self.names.items()) if n not in skip]
        kept = [(n, t) for n, t in rows if not any(math.isnan(v) for v in t[:3])]
        observed = DayObs(
            hub_day=hub_day,
            names=tuple(n for n, _ in kept),
            y=np.array([t[0] for _, t in kept], dtype=np.float64),
            beta_theme=np.array([t[1] for _, t in kept], dtype=np.float64),
            theta_target=np.array([t[2] for _, t in kept], dtype=np.float64),
            asian=np.array([t[3] for _, t in kept], dtype=np.bool_),
            hub_name=np.array([n in self.all_hubs for n, _ in kept], dtype=np.bool_),
        )
        return observed, sum(1 for _, t in kept if t[4])

    def _target(
        self, series: NameSeries, stamp: pd.Timestamp
    ) -> tuple[float, float, float, bool, bool]:
        index = pd.DatetimeIndex(series.ar.index)
        p = int(index.get_indexer(pd.DatetimeIndex([stamp]))[0])
        if p < 0:
            return math.nan, math.nan, math.nan, False, False
        beta = _value(series.beta_theme, p)
        if series.calendar == Calendar.US:
            return _value(series.ar, p), beta, _value(series.theta, p), False, False
        y = _value(series.ar, p) + _value(series.ar, p + 1)
        theta = _value(series.theta, p) + _value(series.theta, p + 1)
        long_gap = p + 1 < len(index) and (index[p + 1] - index[p]).days > MAX_PAIR_GAP_DAYS
        return y, beta, theta, True, bool(long_gap)

    def sigma_at(self, name: str, day: date) -> float:
        series = self.names[name]
        if name not in self._sigmas:
            self._sigmas[name] = ewma_std(series.ar).shift(1)
        index = pd.DatetimeIndex(series.ar.index)
        p = int(index.get_indexer(pd.DatetimeIndex([pd.Timestamp(day)]))[0])
        return _value(self._sigmas[name], p) if p >= 0 else math.nan

    def beta_as_of(self, name: str, day: date) -> float:
        known = self.names[name].beta_theme.loc[: pd.Timestamp(day)].dropna()
        return float(known.iloc[-1]) if len(known) else math.nan

    def first_beta(self, name: str) -> float:
        known = self.names[name].beta_theme.dropna()
        return float(known.iloc[0]) if len(known) else math.nan

    def sessions_after(self, day: date) -> int:
        return int(len(self.us_index) - self.us_index.searchsorted(pd.Timestamp(day), side="right"))

    def missing(self, day: date) -> list[str]:
        stamp = pd.Timestamp(day)
        return sorted(n for n, s in self.names.items() if not _has_bars(s, stamp))

    def ready(self, day: date) -> bool:
        if pd.Timestamp(day) not in self.us_index:
            return False
        return not self.missing(day) or self.sessions_after(day) >= WAIT_SESSIONS
