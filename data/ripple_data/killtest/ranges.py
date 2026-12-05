import math
from dataclasses import dataclass

import numpy as np

from ripple_data.killtest.fitting import phi_for
from ripple_data.killtest.graph import Graph
from ripple_data.killtest.models import DayObs, Fit, FloatArray

ALPHA_80 = 0.2
MIN_NAME_DAYS = 100
COVERAGE = (0.70, 0.90)
P_BETTER_RANGE = 0.90
RANGE_DRAWS = 10_000
RANGE_SEED = 20261205
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"


@dataclass(frozen=True)
class Centres:
    names: tuple[str, ...]
    y: FloatArray
    model: FloatArray
    baseline: FloatArray
    sigma: FloatArray


def centres(day: DayObs, graph: Graph, fit: Fit, sigma: FloatArray) -> Centres:
    hub = day.hub_day.hub
    move = day.hub_day.ar_hub
    feature = graph.first_hop(hub, day.names)["supplier"]
    b1 = day.beta_theme * phi_for(fit, hub) * move
    keep = (feature != 0) & np.isfinite(sigma) & (sigma > 0)
    model = b1 + fit.kappa.get("supplier", 0.0) * feature * move
    return Centres(
        names=tuple(n for n, k in zip(day.names, keep, strict=True) if k),
        y=day.y[keep],
        model=model[keep],
        baseline=b1[keep],
        sigma=sigma[keep],
    )


def quantiles(found: list[Centres]) -> dict[str, list[float]]:
    if not found:
        return {"model": [math.nan, math.nan], "baseline": [math.nan, math.nan]}
    y = np.concatenate([c.y for c in found])
    sigma = np.concatenate([c.sigma for c in found])
    result = {}
    for key in ("model", "baseline"):
        centre = np.concatenate([getattr(c, key) for c in found])
        z = (y - centre) / sigma
        result[key] = [float(v) for v in np.percentile(z, [10, 90])] if z.size else [math.nan] * 2
    return result


def interval_score(low: FloatArray, high: FloatArray, y: FloatArray) -> FloatArray:
    penalty = 2.0 / ALPHA_80
    below = np.maximum(low - y, 0.0)
    above = np.maximum(y - high, 0.0)
    return np.asarray((high - low) + penalty * below + penalty * above, dtype=np.float64)


def range_rows(found: Centres, q: dict[str, list[float]]) -> dict[str, object]:
    body: dict[str, object] = {"names": list(found.names), "y": found.y.round(6).tolist()}
    for key in ("model", "baseline"):
        centre = getattr(found, key)
        low = centre + found.sigma * q[key][0]
        high = centre + found.sigma * q[key][1]
        body[key] = {
            "low": low.round(6).tolist(),
            "high": high.round(6).tolist(),
            "score": interval_score(low, high, found.y).round(6).tolist(),
        }
    return body


def _arrays(rows: list[dict[str, object]], key: str, field: str) -> list[FloatArray]:
    out = []
    for row in rows:
        part = row.get(key)
        values = part.get(field) if isinstance(part, dict) else []
        out.append(np.asarray(values if isinstance(values, list) else [], dtype=np.float64))
    return out


def _paired_share(model: FloatArray, baseline: FloatArray, counts: FloatArray) -> float:
    rng = np.random.default_rng(RANGE_SEED)
    picks = rng.integers(0, counts.size, size=(RANGE_DRAWS, counts.size))
    totals = counts[picks].sum(axis=1)
    better = model[picks].sum(axis=1) < baseline[picks].sum(axis=1)
    return float(np.mean(better[totals > 0])) if np.any(totals > 0) else math.nan


def range_test(rows: list[dict[str, object]]) -> dict[str, object]:
    ys = [np.asarray(r.get("y") or [], dtype=np.float64) for r in rows]
    lows, highs = _arrays(rows, "model", "low"), _arrays(rows, "model", "high")
    model = np.array([s.sum() for s in _arrays(rows, "model", "score")], dtype=np.float64)
    baseline = np.array([s.sum() for s in _arrays(rows, "baseline", "score")], dtype=np.float64)
    counts = np.array([y.size for y in ys], dtype=np.float64)
    name_days = int(counts.sum())
    covered = sum(
        int(np.sum((lo <= y) & (y <= hi))) for lo, hi, y in zip(lows, highs, ys, strict=True)
    )
    coverage = covered / name_days if name_days else math.nan
    share = _paired_share(model, baseline, counts) if name_days else math.nan
    if name_days < MIN_NAME_DAYS:
        verdict = INCONCLUSIVE
    elif COVERAGE[0] <= coverage <= COVERAGE[1] and share >= P_BETTER_RANGE:
        verdict = PASS
    else:
        verdict = FAIL
    return {
        "verdict": verdict,
        "name_days": name_days,
        "coverage_80": coverage if name_days else None,
        "mean_interval_score": float(model.sum() / name_days) if name_days else None,
        "mean_interval_score_baseline": float(baseline.sum() / name_days) if name_days else None,
        "share_of_resamples_better": share if name_days else None,
    }
