import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import rankdata

from ripple_contracts.enums import JudgeConfidence, SectorCall, SectorStrength
from ripple_contracts.judgement import (
    CONFIDENCE_WEIGHT,
    SECTOR_DIRECTION,
    SECTOR_STRENGTH,
    BaselineSign,
    SectorJudgement,
)
from ripple_data.killtest.judged import theme_mean
from ripple_data.killtest.models import FloatArray

SCRAMBLE_SEED = 20261206
DIGITS = 4
GRID_TOLERANCE = 1e-9

type Json = dict[str, object]


def theme_grid() -> tuple[float, ...]:
    found = {1.0}
    for direction in SECTOR_DIRECTION.values():
        for strength in SECTOR_STRENGTH.values():
            for weight in CONFIDENCE_WEIGHT.values():
                found.add(round(direction * strength * weight + 1.0 - weight, 9))
    return tuple(sorted(found))


THEME_GRID = theme_grid()


def grid_index(value: float) -> int:
    for position, point in enumerate(THEME_GRID):
        if math.isclose(point, value, abs_tol=GRID_TOLERANCE):
            return position
    raise ValueError(f"theme mean {value} is not a J-MAP value")


def spearman_rows(predictions: FloatArray, realised: FloatArray) -> FloatArray:
    if realised.size < 2:
        return np.zeros(predictions.shape[0])
    a = rankdata(predictions, axis=1)
    a = a - a.mean(axis=1, keepdims=True)
    b = rankdata(realised)
    b = b - b.mean()
    denominator = np.sqrt(np.sum(a * a, axis=1) * float(np.dot(b, b)))
    numerator = a @ b
    safe = np.where(denominator == 0, 1.0, denominator)
    return np.asarray(np.where(denominator == 0, 0.0, numerator / safe), dtype=np.float64)


def _grid_rows(b1: FloatArray, links: FloatArray, realised: FloatArray) -> FloatArray:
    grid = np.array(THEME_GRID)
    stacked = grid[None, :, None] * b1[None, None, :] + links[:, None, :]
    flat = stacked.reshape(-1, b1.size)
    return spearman_rows(flat, realised).reshape(links.shape[0], grid.size)


def scramble_table(
    b1: FloatArray, identity: FloatArray, matched: FloatArray, realised: FloatArray
) -> Json:
    own = _grid_rows(b1, identity[None, :], realised)[0]
    rows = _grid_rows(b1, matched, realised) if matched.size else np.empty((0, own.size))
    return {
        "grid": list(THEME_GRID),
        "identity": [round(float(v), DIGITS) for v in own],
        "matched": [[round(float(v), DIGITS) for v in row] for row in rows],
    }


def sector_json(sector: SectorJudgement | None) -> Json | None:
    if sector is None:
        return None
    return {
        "call": sector.call.value,
        "strength": sector.strength.value,
        "confidence": sector.confidence.value,
    }


def sector_from(body: object) -> SectorJudgement | None:
    if not isinstance(body, dict):
        return None
    return SectorJudgement(
        call=SectorCall(str(body.get("call"))),
        strength=SectorStrength(str(body.get("strength"))),
        confidence=JudgeConfidence(str(body.get("confidence"))),
        rationale="",
    )


@dataclass(frozen=True)
class ScrambleDay:
    b1: float
    own: int
    sector: SectorJudgement | None
    baseline: BaselineSign
    identity: FloatArray
    matched: FloatArray

    def index_for(self, donor: SectorJudgement | None) -> int:
        return grid_index(theme_mean(donor, self.baseline))


def _number(body: object, key: str) -> float:
    found = body.get(key) if isinstance(body, dict) else None
    return float(found) if isinstance(found, int | float) else math.nan


def _dict(body: object) -> Json:
    return body if isinstance(body, dict) else {}


def scramble_day(row: Json) -> ScrambleDay:
    theme, table = _dict(row.get("theme")), _dict(row.get("scramble"))
    baseline: BaselineSign = -1 if theme.get("baseline_sign") == -1 else 1
    sector = sector_from(theme.get("sector"))
    matched = table.get("matched")
    return ScrambleDay(
        b1=_number(row.get("spearman"), "B1"),
        own=grid_index(_number(theme, "mean")),
        sector=sector,
        baseline=baseline,
        identity=np.asarray(table.get("identity") or [], dtype=np.float64),
        matched=np.asarray(matched if isinstance(matched, list) else [], dtype=np.float64),
    )


def _p(gains: Sequence[float], real: float) -> float:
    found = np.asarray(gains, dtype=np.float64)
    if not found.size:
        return math.nan
    return float((1 + np.count_nonzero(found >= real)) / (found.size + 1))


def scramble_test(rows: list[Json], gain: float, seed: int = SCRAMBLE_SEED) -> Json:
    days = [scramble_day(r) for r in rows]
    draws = min((d.matched.shape[0] for d in days), default=0)
    if not days or not draws or math.isnan(gain):
        return {"draws": draws, "p_scrambled": None, "p_label_only": None, "p_day_only": None}
    rng = np.random.default_rng(seed)
    both, labels, moved = [], [], []
    for k in range(draws):
        order = rng.permutation(len(days))
        donors = [days[int(j)].sector for j in order]
        both.append(
            float(
                np.mean(
                    [d.matched[k, d.index_for(s)] - d.b1 for d, s in zip(days, donors, strict=True)]
                )
            )
        )
        labels.append(float(np.mean([d.matched[k, d.own] - d.b1 for d in days])))
        moved.append(
            float(
                np.mean(
                    [d.identity[d.index_for(s)] - d.b1 for d, s in zip(days, donors, strict=True)]
                )
            )
        )
    return {
        "draws": draws,
        "seed": seed,
        "p_scrambled": round(_p(both, gain), DIGITS),
        "mean_scrambled_gain": round(float(np.mean(both)), DIGITS),
        "p_label_only": round(_p(labels, gain), DIGITS),
        "p_day_only": round(_p(moved, gain), DIGITS),
    }
