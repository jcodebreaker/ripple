import numpy as np
import pandas as pd

from ripple_contracts.world import (
    CHANNEL_UNIT,
    HORIZON_SESSIONS,
    MARKET_SYMBOL,
    AnalogueEvent,
    Catalogue,
    CatalogueRow,
    ChannelUnit,
    EntityRecord,
    EventLibrary,
    Horizon,
    RecordEntry,
    Ring,
)
from ripple_data.market.returns import MAX_PAIR_GAP_DAYS
from ripple_data.world.moves import WINDOW, horizons
from ripple_data.world.panel import Floats, WorldPanel, session_day

MARKET_ID = "idx_sp500"

type Positions = np.ndarray[tuple[int], np.dtype[np.int64]]


def plain_row(row: CatalogueRow) -> bool:
    yield_row = (
        row.yardstick_for is not None
        and CHANNEL_UNIT[row.yardstick_for] is ChannelUnit.YIELD_CHANGE
    )
    return row.ring is Ring.MARKET or yield_row


def paired_us(sessions: pd.DatetimeIndex, us: pd.DatetimeIndex, same: bool) -> Positions:
    if same:
        return np.arange(len(sessions), dtype=np.int64)
    found = us.searchsorted(sessions, side="left").astype(np.int64) - 1
    out: Positions = np.full(len(sessions), -1, dtype=np.int64)
    for i, j in enumerate(found.tolist()):
        if j >= 0 and (sessions[i] - us[j]).days <= MAX_PAIR_GAP_DAYS:
            out[i] = j
    return out


def _start(
    sessions: pd.DatetimeIndex, us: pd.DatetimeIndex, pairs: Positions, event: AnalogueEvent
) -> int | None:
    stamp = pd.Timestamp(event.first_session)
    hits = np.flatnonzero((pairs >= 0) & (us[np.maximum(pairs, 0)] >= stamp))
    if len(hits) == 0 or len(us) == 0:
        return None
    start = int(hits[0])
    return start if start + WINDOW <= len(sessions) else None


def _entry(
    y: Floats, m: Floats, pairs: Positions, start: int, plain: bool
) -> dict[Horizon, float] | None:
    yw = y[start : start + WINDOW]
    if not np.isfinite(yw).all():
        return None
    move: dict[Horizon, float] = {}
    for h, n in HORIZON_SESSIONS.items():
        own = float(yw[:n].sum())
        if plain:
            move[h] = own
            continue
        lo, hi = int(pairs[start]), int(pairs[start + n - 1])
        if lo < 0 or hi < lo or not np.isfinite(m[lo : hi + 1]).all():
            return None
        move[h] = own - float(m[lo : hi + 1].sum())
    return move


def entity_record(panel: WorldPanel, row: CatalogueRow, library: EventLibrary) -> EntityRecord:
    plain = plain_row(row)
    sessions, us = panel.sessions_of(row.symbol), panel.us_sessions
    y, m = panel.returns(row.symbol), panel.returns(MARKET_SYMBOL)
    pairs = paired_us(sessions, us, panel.is_us(row.symbol))
    entries = []
    for event in library.events:
        start = _start(sessions, us, pairs, event)
        move = None if start is None else _entry(y, m, pairs, start, plain)
        if start is None or move is None:
            continue
        entries.append(
            RecordEntry(
                event_id=event.event_id,
                move=horizons(move),
                end_session=session_day(sessions, start + WINDOW - 1),
            )
        )
    return EntityRecord(
        target_id=row.target_id, market_id=None if plain else MARKET_ID, entries=entries
    )


def entity_records(
    panel: WorldPanel, catalogue: Catalogue, library: EventLibrary
) -> list[EntityRecord]:
    return [entity_record(panel, row, library) for row in catalogue.rows if panel.has(row.symbol)]
