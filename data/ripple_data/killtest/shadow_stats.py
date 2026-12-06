import math

import numpy as np

from ripple_data.killtest.evaluate import BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, bootstrap
from ripple_data.killtest.forward import ranges_of
from ripple_data.killtest.models import FloatArray
from ripple_data.killtest.ranges import MIN_NAME_DAYS, RANGE_DRAWS, RANGE_SEED
from ripple_data.killtest.shadow import (
    B3_GAP_DAYS,
    B3_SHRINK_DAYS,
    BLEND_VARIANTS,
    BLEND_WEIGHT,
    blend_key,
)

LEVELS = (0.05, 0.10, 0.50, 0.90, 0.95)
HOLM_ALPHA = 0.10
SHADOW_MARGIN = 0.05
C1 = blend_key(BLEND_WEIGHT)
FAMILY = {
    "S1_range_pinball_skill": "pinball skill of the P40 model range over the sector-only range "
    "is above 0",
    "S2_c1_not_worse_than_b1": f"{C1} is not worse than B1 by more than {SHADOW_MARGIN} in "
    "mean Spearman",
    "S3_b2_beats_b3": "B2 beats B3 in mean Spearman",
    "S4_c1_beats_b3": f"{C1} beats B3 in mean Spearman",
}

type Json = dict[str, object]


def shadow_rules() -> Json:
    return {
        "status": "secondary shadow items; none changes what P41 lets the product show",
        "range_pinball": {
            "levels": list(LEVELS),
            "quantiles": "5th, 10th, 50th, 90th and 95th percentiles of (y - c) / sigma over "
            "the past supplier name-days, frozen in this file; c and sigma per name-day are "
            "recovered from the P40 range stored in the v2.1 day row",
            "loss": "mean pinball loss over the five levels, summed per day",
            "skill": "1 - loss(P40 model range) / loss(sector-only range)",
            "interval": "paired day-level bootstrap",
            "bootstrap_draws": RANGE_DRAWS,
            "bootstrap_seed": RANGE_SEED,
            "p_value": "share of resamples with skill at most 0",
            "min_name_days": MIN_NAME_DAYS,
            "p40_coverage_check": "unchanged",
        },
        "c1_blend": {
            "formula": "z(B1) + weight * z(x_supplier * hub move), z-scored within the day "
            "over the scored names (population sd; a constant term scores 0)",
            "weight": BLEND_WEIGHT,
            "unverdicted_weights": list(BLEND_VARIANTS),
            "link_term": "first-hop direct supplier strength from the hub, as in the P40 "
            "range centre; customer, rival and further hops enter at 0",
            "b1": "the B1 arm's predictions on the day's scored names with the frozen v2.1 fit",
        },
        "b3_empirical_hub_day_beta": {
            "formula": "((n * b + k * beta_theme * phi_hub) / (n + k)) * hub move",
            "b": "least-squares slope through the origin of the name's target on the hub's "
            "abnormal move over the same hub's development, holdout and forward candidate "
            "days, thin ones included, dated at least "
            f"{B3_GAP_DAYS} calendar days before the scored day",
            "n": "number of those days with a finite non-zero hub move on which the name has "
            "a finite target",
            "k": B3_SHRINK_DAYS,
            "phi_hub": "frozen v2.1 fit",
        },
        "family": FAMILY,
        "s2_margin": SHADOW_MARGIN,
        "s2_to_s4_bootstrap_draws": BOOTSTRAP_DRAWS,
        "s2_to_s4_bootstrap_seed": BOOTSTRAP_SEED,
        "p_value": "share of day-level resamples in which the tested condition fails",
        "holm_alpha": HOLM_ALPHA,
        "holm": "inconclusive members enter with p = 1; judged at the 20 and 40 day checkpoints",
    }


def pinball(prediction: FloatArray, y: FloatArray, level: float) -> FloatArray:
    error = y - prediction
    return np.asarray(np.maximum(level * error, (level - 1.0) * error), dtype=np.float64)


def _day_loss(row: Json, key: str, q80: list[float], q5: list[float]) -> tuple[float, int]:
    part = row.get(key)
    body = part if isinstance(part, dict) else {}
    y = np.asarray(row.get("y") or [], dtype=np.float64)
    low = np.asarray(body.get("low") or [], dtype=np.float64)
    high = np.asarray(body.get("high") or [], dtype=np.float64)
    sigma = (high - low) / (q80[1] - q80[0])
    centre = low - sigma * q80[0]
    losses = [pinball(centre + sigma * z, y, lv) for z, lv in zip(q5, LEVELS, strict=True)]
    return float(np.mean(losses, axis=0).sum()) if y.size else 0.0, int(y.size)


def range_losses(
    days: list[Json], q80: dict[str, list[float]], q5: dict[str, list[float]]
) -> tuple[FloatArray, FloatArray, FloatArray]:
    found = {
        key: [_day_loss(r, key, q80[key], q5[key]) for r in ranges_of(days)]
        for key in ("model", "baseline")
    }
    model = np.array([v for v, _ in found["model"]], dtype=np.float64)
    baseline = np.array([v for v, _ in found["baseline"]], dtype=np.float64)
    counts = np.array([n for _, n in found["model"]], dtype=np.float64)
    return model, baseline, counts


def pinball_skill(
    days: list[Json], q80: dict[str, list[float]], q5: dict[str, list[float]]
) -> Json:
    model, baseline, counts = range_losses(days, q80, q5)
    name_days = int(counts.sum())
    if name_days < MIN_NAME_DAYS or baseline.sum() <= 0:
        return {"name_days": name_days, "skill": None, "interval_95": None, "p_value": None}
    rng = np.random.default_rng(RANGE_SEED)
    picks = rng.integers(0, counts.size, size=(RANGE_DRAWS, counts.size))
    skills = 1.0 - model[picks].sum(axis=1) / baseline[picks].sum(axis=1)
    low, high = np.percentile(skills, [2.5, 97.5])
    return {
        "name_days": name_days,
        "mean_pinball_model": round(float(model.sum() / name_days), 6),
        "mean_pinball_baseline": round(float(baseline.sum() / name_days), 6),
        "skill": round(float(1.0 - model.sum() / baseline.sum()), 4),
        "interval_95": [round(float(low), 4), round(float(high), 4)],
        "p_value": round(float(np.mean(skills <= 0)), 4),
    }


def _rho(row: Json, arm: str) -> float:
    found = row.get("spearman")
    value = found.get(arm) if isinstance(found, dict) else None
    return float(value) if isinstance(value, int | float) else math.nan


def _gain(rows: list[Json], arm: str, base: str, shift: float) -> Json:
    gains = np.array([_rho(r, arm) - _rho(r, base) for r in rows], dtype=np.float64)
    if gains.size == 0 or not np.all(np.isfinite(gains)):
        return {"gain": None, "p_value": None}
    share = bootstrap(gains + shift)[0]
    return {"gain": round(float(gains.mean()), 4), "p_value": round(1.0 - share, 4)}


def holm(p_values: dict[str, float | None], alpha: float = HOLM_ALPHA) -> dict[str, Json]:
    filled = {k: 1.0 if v is None else v for k, v in p_values.items()}
    order = sorted(filled, key=lambda k: (filled[k], k))
    size = len(order)
    found: dict[str, Json] = {}
    running = 0.0
    still = True
    for rank, key in enumerate(order):
        running = max(running, min(1.0, (size - rank) * filled[key]))
        still = still and filled[key] <= alpha / (size - rank)
        found[key] = {"p_value": p_values[key], "p_holm": round(running, 4), "rejected": still}
    return {k: found[k] for k in p_values}


def joined(days: list[Json], shadow: list[Json]) -> list[Json] | None:
    by_date = {str(r.get("date")): r.get("shadow") for r in shadow}
    rows: list[Json] = []
    for day in days:
        found = by_date.get(str(day.get("date")))
        if not isinstance(found, dict):
            return None
        rho = found.get("spearman")
        own = dict(rho) if isinstance(rho, dict) else {}
        rows.append({"spearman": {**own, "B2": _rho(day, "B2")}})
    return rows


def shadow_block(days: list[Json], links: list[Json], quantiles: Json) -> Json:
    q80 = quantiles.get("q80")
    q5 = quantiles.get("levels_5")
    skill = pinball_skill(days, q80, q5) if isinstance(q80, dict) and isinstance(q5, dict) else {}
    rows = joined(days, links) or []
    arms = ["B1", C1, *(blend_key(w) for w in BLEND_VARIANTS), "B3"]
    means = {a: round(float(np.mean([_rho(r, a) for r in rows])), 4) for a in arms} if rows else {}
    tests = {
        "S2_c1_not_worse_than_b1": _gain(rows, C1, "B1", SHADOW_MARGIN),
        "S3_b2_beats_b3": _gain(rows, "B2", "B3", 0.0),
        "S4_c1_beats_b3": _gain(rows, C1, "B3", 0.0),
    }
    p_values = {"S1_range_pinball_skill": _p(skill), **{k: _p(v) for k, v in tests.items()}}
    return {
        "days": len(rows),
        "mean_spearman": means,
        "range_pinball": skill,
        "tests": tests,
        "holm": holm(p_values),
    }


def _p(body: Json) -> float | None:
    value = body.get("p_value")
    return float(value) if isinstance(value, int | float) else None
