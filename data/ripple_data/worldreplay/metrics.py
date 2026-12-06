import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from ripple_contracts.world import Horizon, Ring
from ripple_data.killtest.evaluate import bootstrap
from ripple_data.killtest.metrics import spearman
from ripple_data.killtest.ranges import interval_score
from ripple_data.worldreplay.arms import ArmBands, Bands, FloatArray
from ripple_data.worldreplay.registration import (
    BASELINE_ARMS,
    BOOTSTRAP_DRAWS,
    BOOTSTRAP_SEED,
    COVERAGE_RANGE,
    HORIZONS,
    MIN_EVENTS,
    NOT_WORSE_MARGIN,
    P_NOT_WORSE,
    PRIMARY_HORIZON,
    RIPPLE_ARMS,
    Arm,
)

type Json = dict[str, object]
type Values = dict[str, float | None]
type BoolArray = npt.NDArray[np.bool_]

DIGITS = 6
MET, NOT_MET, TOO_FEW = "met", "not_met", "too_few_events"
MIN_RANKED = 2
RINGS = {"ring0": Ring.MARKET, "ring1": Ring.GROUPS}


@dataclass(frozen=True)
class EventCase:
    target_ids: tuple[str, ...]
    rings: tuple[Ring, ...]
    ranked: BoolArray
    outcome: dict[Horizon, FloatArray]
    arms: ArmBands


def clean(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, DIGITS) + 0.0


def direction_share(point: FloatArray, outcome: FloatArray, include: BoolArray) -> float | None:
    tries = int(include.sum())
    if tries == 0:
        return None
    hits = include & (point != 0) & (np.sign(point) == np.sign(outcome))
    return int(hits.sum()) / tries


def coverage(bands: Bands, outcome: FloatArray) -> float | None:
    if outcome.size == 0:
        return None
    return float(np.mean((bands.low <= outcome) & (outcome <= bands.high)))


def mean_interval(bands: Bands, outcome: FloatArray, ranked: BoolArray) -> float | None:
    if not ranked.any():
        return None
    scores = interval_score(bands.low[ranked], bands.high[ranked], outcome[ranked])
    return float(scores.mean())


def rank(bands: Bands, outcome: FloatArray, ranked: BoolArray) -> float | None:
    if int(ranked.sum()) < MIN_RANKED:
        return None
    return spearman(bands.point[ranked], outcome[ranked])


def arm_values(case: EventCase, arm: Arm) -> Values:
    values: Values = {}
    rings = np.array([int(r) for r in case.rings])
    for h in HORIZONS:
        bands, y = case.arms[arm][h], case.outcome[h]
        values[f"spearman_{h.value}"] = rank(bands, y, case.ranked)
        for name, ring in RINGS.items():
            values[f"direction_{name}_{h.value}"] = direction_share(bands.point, y, rings == ring)
        values[f"coverage_{h.value}"] = coverage(bands, y)
        values[f"interval_{h.value}"] = mean_interval(bands, y, case.ranked)
        own = values[f"interval_{h.value}"]
        none = mean_interval(case.arms[Arm.W0][h], y, case.ranked)
        skill = None if own is None or none is None or none <= 0 else 1.0 - own / none
        values[f"interval_skill_{h.value}"] = skill
    return values


def event_values(case: EventCase) -> dict[str, Values]:
    return {arm.value: arm_values(case, arm) for arm in Arm}


def metric_keys() -> list[str]:
    keys = []
    for h in HORIZONS:
        keys.append(f"spearman_{h.value}")
        keys += [f"direction_{name}_{h.value}" for name in RINGS]
        keys += [f"coverage_{h.value}", f"interval_{h.value}", f"interval_skill_{h.value}"]
    return sorted(keys)


def column(rows: Sequence[dict[str, Values]], arm: Arm, key: str) -> list[float]:
    found = [row[arm.value][key] for row in rows]
    return [v for v in found if v is not None]


def paired(rows: Sequence[dict[str, Values]], arm: Arm, base: Arm, key: str) -> FloatArray:
    gains = [
        a - b
        for row in rows
        if (a := row[arm.value][key]) is not None and (b := row[base.value][key]) is not None
    ]
    return np.asarray(gains, dtype=np.float64)


def means(rows: Sequence[dict[str, Values]]) -> Json:
    out: Json = {}
    for arm in Arm:
        body: Json = {}
        for key in metric_keys():
            values = column(rows, arm, key)
            body[key] = clean(math.fsum(values) / len(values)) if values else None
        out[arm.value] = body
    return out


def _boot(values: FloatArray) -> tuple[float, float, float] | None:
    if values.size == 0:
        return None
    return bootstrap(values, BOOTSTRAP_DRAWS, BOOTSTRAP_SEED)


def not_worse(rows: Sequence[dict[str, Values]]) -> Json:
    key = f"spearman_{PRIMARY_HORIZON.value}"
    gains = paired(rows, Arm.W, Arm.W2, key)
    shifted = _boot(gains + NOT_WORSE_MARGIN)
    spread = _boot(gains)
    p = shifted[0] if shifted is not None else None
    if gains.size < MIN_EVENTS or p is None:
        status = TOO_FEW
    else:
        status = MET if p >= P_NOT_WORSE else NOT_MET
    return {
        "events": int(gains.size),
        "mean_gain": clean(float(gains.mean())) if gains.size else None,
        "p_not_worse": clean(p),
        "interval_95": [clean(spread[1]), clean(spread[2])] if spread is not None else None,
        "status": status,
    }


def coverage_reading(rows: Sequence[dict[str, Values]]) -> Json:
    values = np.asarray(column(rows, Arm.W, f"coverage_{PRIMARY_HORIZON.value}"))
    spread = _boot(values)
    mean = float(values.mean()) if values.size else None
    if values.size < MIN_EVENTS or mean is None:
        status = TOO_FEW
    else:
        status = MET if COVERAGE_RANGE[0] <= mean <= COVERAGE_RANGE[1] else NOT_MET
    return {
        "events": int(values.size),
        "mean_coverage": clean(mean),
        "interval_95": [clean(spread[1]), clean(spread[2])] if spread is not None else None,
        "status": status,
    }


def comparisons(rows: Sequence[dict[str, Values]]) -> Json:
    out: Json = {}
    for arm in RIPPLE_ARMS:
        for base in BASELINE_ARMS:
            for h in HORIZONS:
                gains = paired(rows, arm, base, f"spearman_{h.value}")
                found = _boot(gains)
                out[f"{arm.value}_vs_{base.value}_{h.value}"] = {
                    "events": int(gains.size),
                    "mean_spearman_gain": clean(float(gains.mean())) if gains.size else None,
                    "p_better": clean(found[0]) if found is not None else None,
                }
    return out
