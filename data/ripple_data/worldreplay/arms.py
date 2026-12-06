import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import numpy.typing as npt

from ripple_contracts.enums import Stage
from ripple_contracts.models import Band
from ripple_contracts.world import (
    HORIZON_SESSIONS,
    Catalogue,
    Channel,
    EntityRecord,
    Horizon,
    WorldMove,
    WorldSpec,
    WorldTarget,
    world_seed,
)
from ripple_data.world.moves import WINDOW
from ripple_data.world.panel import WorldPanel, start_position
from ripple_data.world.records import MARKET_ID
from ripple_data.worldreplay.registration import HORIZONS, N_RUNS, RECORD_RULE, Z80, Arm
from ripple_engine import RecordPath, WorldVersionResult, replay_world

type FloatArray = npt.NDArray[np.float64]
type Moves = dict[str, dict[Horizon, float]]

PERCENT = 100.0
ENGINE_PATHS: Mapping[Arm, RecordPath] = {
    Arm.W_CHANNEL: "channel",
    Arm.W_RECORD: "record",
    Arm.W: "mix",
}


@dataclass(frozen=True)
class Bands:
    point: FloatArray
    low: FloatArray
    high: FloatArray


type ArmBands = dict[Arm, dict[Horizon, Bands]]


def _local_move(panel: WorldPanel, symbol: str, end: date) -> dict[Horizon, float]:
    start = start_position(panel.sessions_of(symbol), end) - WINDOW + 1
    y = panel.returns(symbol)
    return {h: float(y[start : start + n].sum()) for h, n in HORIZON_SESSIONS.items()}


def realised_moves(
    panel: WorldPanel, catalogue: Catalogue, records: Sequence[EntityRecord], event_id: str
) -> Moves:
    found: Moves = {}
    for record in records:
        entry = next((e for e in record.entries if e.event_id == event_id), None)
        if entry is None:
            continue
        if record.market_id is None:
            found[record.target_id] = {h: entry.move.at(h) for h in Horizon}
        else:
            symbol = catalogue.row(record.target_id).symbol
            found[record.target_id] = _local_move(panel, symbol, entry.end_session)
    return found


def _mean(values: list[float]) -> float | None:
    return math.fsum(values) / len(values) if values else None


class Baselines:
    def __init__(
        self,
        panel: WorldPanel,
        catalogue: Catalogue,
        records: Sequence[EntityRecord],
        event_ids: Sequence[str],
    ) -> None:
        self._moves = [realised_moves(panel, catalogue, records, k) for k in event_ids]

    def mean_move(self, target_id: str, horizon: Horizon) -> float | None:
        return _mean([m[target_id][horizon] for m in self._moves if target_id in m])


def _half_width(target: WorldTarget, horizon: Horizon) -> float:
    return Z80 * target.sensitivity.swing.at(horizon) * PERCENT


def _bands(points: list[float], halves: list[float]) -> Bands:
    point = np.asarray(points, dtype=np.float64)
    half = np.asarray(halves, dtype=np.float64)
    return Bands(point=point, low=point - half, high=point + half)


def _market_point(target: WorldTarget, base: Baselines, horizon: Horizon) -> float:
    market = base.mean_move(MARKET_ID, horizon)
    beta = target.sensitivity.coefficients[Channel.EQUITY_RISK]
    return 0.0 if market is None else beta * market * PERCENT


def _sector_point(target: WorldTarget, base: Baselines, horizon: Horizon) -> float:
    group = target.row.sector or target.target_id
    found = base.mean_move(group, horizon)
    return _market_point(target, base, horizon) if found is None else found * PERCENT


def baseline_bands(targets: Sequence[WorldTarget], base: Baselines) -> ArmBands:
    out: ArmBands = {Arm.W0: {}, Arm.W1: {}, Arm.W2: {}}
    for h in HORIZONS:
        halves = [_half_width(t, h) for t in targets]
        out[Arm.W0][h] = _bands([0.0] * len(targets), halves)
        out[Arm.W1][h] = _bands([_market_point(t, base, h) for t in targets], halves)
        out[Arm.W2][h] = _bands([_sector_point(t, base, h) for t in targets], halves)
    return out


def band_at(move: WorldMove, horizon: Horizon) -> Band:
    return {Horizon.H1: move.h1, Horizon.H5: move.h5, Horizon.H20: move.h20}[horizon]


def _engine_bands(
    result: WorldVersionResult, targets: Sequence[WorldTarget]
) -> dict[Horizon, Bands]:
    out: dict[Horizon, Bands] = {}
    for h in HORIZONS:
        bands = [band_at(result.target(t.target_id), h) for t in targets]
        out[h] = Bands(
            point=np.array([b.p50[0] for b in bands], dtype=np.float64),
            low=np.array([b.p10[0] for b in bands], dtype=np.float64),
            high=np.array([b.p90[0] for b in bands], dtype=np.float64),
        )
    return out


def _with_fallback(own: Bands, fallback: Bands, use: npt.NDArray[np.bool_]) -> Bands:
    return Bands(
        point=np.where(use, fallback.point, own.point),
        low=np.where(use, fallback.low, own.low),
        high=np.where(use, fallback.high, own.high),
    )


def engine_bands(
    spec: WorldSpec, targets: Sequence[WorldTarget], sector: dict[Horizon, Bands]
) -> ArmBands:
    seed = world_seed(spec.input_hash, Stage.FINAL, N_RUNS)
    out: ArmBands = {}
    for arm, path in ENGINE_PATHS.items():
        result = replay_world(spec, seed, N_RUNS, Stage.FINAL, path=path)
        out[arm] = _engine_bands(result, targets)
    few = np.array(
        [len(t.record.entries) < RECORD_RULE.min_events for t in targets], dtype=np.bool_
    )
    out[Arm.W_RECORD] = {h: _with_fallback(b, sector[h], few) for h, b in out[Arm.W_RECORD].items()}
    return out
