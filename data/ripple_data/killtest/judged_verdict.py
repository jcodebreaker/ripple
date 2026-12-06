import math
from dataclasses import dataclass

import numpy as np

from ripple_data.killtest.evaluate import (
    BOOTSTRAP_DRAWS,
    INCONCLUSIVE,
    MIN_DAYS,
    P_BETTER,
    P_PLACEBO,
    RHO_GAIN,
    bootstrap,
    decide,
)
from ripple_data.killtest.forward import CHECKPOINTS, FINAL_DAY
from ripple_data.killtest.judged import ARMS
from ripple_data.killtest.models import FloatArray
from ripple_data.killtest.scramble import SCRAMBLE_SEED, scramble_test

JUDGED_SEED = 20261206
SUPPORTED, NOT_SUPPORTED = "supported", "not supported"
DIGITS = 4

type Json = dict[str, object]


def judged_rules() -> Json:
    return {
        "verdict": "J against B1 on informed days",
        "spearman_gain": RHO_GAIN,
        "bootstrap_probability": P_BETTER,
        "bootstrap_draws": BOOTSTRAP_DRAWS,
        "bootstrap_seed": JUDGED_SEED,
        "ndcg": "mean NDCG@10 of J at least that of B1",
        "p_scrambled": P_PLACEBO,
        "scramble_seed": SCRAMBLE_SEED,
        "scramble": "draw k relabels the non-hub ends of the judged links with the v2.1 matched "
        "mapping k and gives each informed day the sector call of another informed day under "
        "a seeded permutation; p = (1 + #{gain_k >= gain}) / (draws + 1)",
        "min_informed_days": MIN_DAYS,
        "checkpoints": list(CHECKPOINTS),
        "final_informed_day": FINAL_DAY,
        "informed_day": "the sealed pack has at least one document passage and the set carries "
        "no cause_unknown, judge_failed, judge_timeout, judge_budget or no_recording flag",
        "secondary": "J against J0: supported when the gain is above zero with bootstrap "
        "probability at least 0.90 at a checkpoint",
        "reported_only": ["Jtheta", "Jkappa", "all days"],
    }


def _clean(value: float) -> float | None:
    return None if math.isnan(value) else round(value, DIGITS)


def _column(rows: list[Json], key: str, arm: str) -> FloatArray:
    found = []
    for row in rows:
        body = row.get(key)
        value = body.get(arm) if isinstance(body, dict) else None
        found.append(float(value) if isinstance(value, int | float) else math.nan)
    return np.asarray(found, dtype=np.float64)


@dataclass(frozen=True)
class Paired:
    gain: float
    p_better: float
    low: float
    high: float
    ndcg_model: float
    ndcg_against: float

    def to_json(self, rows: int, against: str) -> Json:
        return {
            "days": rows,
            "spearman_gain": _clean(self.gain),
            "bootstrap_p_better": _clean(self.p_better),
            "bootstrap_gain_interval_95": [_clean(self.low), _clean(self.high)],
            "ndcg10": _clean(self.ndcg_model),
            f"ndcg10_{against}": _clean(self.ndcg_against),
        }


def paired(rows: list[Json], model: str, against: str) -> Paired:
    gains = _column(rows, "spearman", model) - _column(rows, "spearman", against)
    p_better, low, high = bootstrap(gains, BOOTSTRAP_DRAWS, JUDGED_SEED)
    return Paired(
        gain=float(gains.mean()),
        p_better=p_better,
        low=low,
        high=high,
        ndcg_model=float(_column(rows, "ndcg10", model).mean()),
        ndcg_against=float(_column(rows, "ndcg10", against).mean()),
    )


def j_against_b1(rows: list[Json], label: str) -> Json:
    if len(rows) < MIN_DAYS:
        return {"days": len(rows), label: INCONCLUSIVE}
    found = paired(rows, "J", "B1")
    scramble = scramble_test(rows, found.gain)
    value = scramble.get("p_scrambled")
    p_scrambled = float(value) if isinstance(value, int | float) else math.nan
    verdict = decide(found.gain, found.p_better, found.ndcg_model, found.ndcg_against, p_scrambled)
    return {**found.to_json(len(rows), "B1"), "scramble": scramble, label: verdict}


def j_against_j0(rows: list[Json], label: str) -> Json:
    if len(rows) < MIN_DAYS:
        return {"days": len(rows), label: INCONCLUSIVE}
    found = paired(rows, "J", "J0")
    supported = found.gain > 0 and found.p_better >= P_BETTER
    return {**found.to_json(len(rows), "J0"), label: SUPPORTED if supported else NOT_SUPPORTED}


def means(rows: list[Json]) -> Json:
    return {
        "days": len(rows),
        "mean_spearman": {a: _clean(float(np.mean(_column(rows, "spearman", a)))) for a in ARMS}
        if rows
        else {},
        "mean_ndcg10": {a: _clean(float(np.mean(_column(rows, "ndcg10", a)))) for a in ARMS}
        if rows
        else {},
    }


def scored(rows: list[Json]) -> list[Json]:
    return sorted((r for r in rows if not r.get("thin")), key=lambda r: str(r.get("date")))


def informed_rows(rows: list[Json]) -> list[Json]:
    return [r for r in scored(rows) if r.get("informed") is True]


def _comparisons(rows: list[Json], label: str) -> Json:
    return {"j_vs_b1": j_against_b1(rows, label), "j_vs_j0": j_against_j0(rows, label)}


def judged_block(rows: list[Json], extra: Json) -> Json:
    days = scored(rows)
    informed = informed_rows(rows)
    return {
        "set": "forward, arm J",
        "informed_days": len(informed),
        "all_days": len(days),
        "days_dropped_for_fewer_than_25_names": len(rows) - len(days),
        "comparisons": _comparisons(informed, "running"),
        "checkpoints": {
            str(size): _comparisons(informed[:size], "verdict")
            for size in CHECKPOINTS
            if len(informed) >= size
        },
        "informed": means(informed),
        "all_days_row": means(days),
        **extra,
    }
