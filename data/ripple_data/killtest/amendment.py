import math

import numpy as np

from ripple_data.killtest.evaluate import (
    BOOTSTRAP_DRAWS,
    BOOTSTRAP_SEED,
    FAIL,
    INCONCLUSIVE,
    PASS,
    bootstrap,
    gains_of,
    summarise,
)
from ripple_data.killtest.forward import CHECKPOINTS, FINAL_DAY, day_score, ranges_of
from ripple_data.killtest.ranges import COVERAGE, MIN_NAME_DAYS
from ripple_data.killtest.shadow_stats import shadow_block, shadow_rules

type Json = dict[str, object]

AMENDMENT_VERSION = "7.4 v2.2"
REGISTERED_ON = "2026-12-05"
RIPPLE_MODEL = "M"
NON_INFERIORITY_MARGIN = 0.05
P_NOT_WORSE = 0.90
QUOTE_BACKED_SHARE = 0.95
FIRST_READ_DAY = CHECKPOINTS[0]
SECTOR_RANGE_LABEL = "based on the sector, not on links"


def rules_json() -> Json:
    return {
        "option_a": {
            "model": RIPPLE_MODEL,
            "against": "B1",
            "non_inferiority_margin": NON_INFERIORITY_MARGIN,
            "bootstrap_probability": P_NOT_WORSE,
            "bootstrap_draws": BOOTSTRAP_DRAWS,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "not_worse": "share of day-level resamples whose mean Spearman of M minus B1 "
            "exceeds minus the margin",
            "top_ten": "mean NDCG@10 of M at least that of B1",
            "quote_backed_share": QUOTE_BACKED_SHARE,
            "quote_backed": "link-days on scored forward days whose link carries at least one "
            "claim with verifier result exact or partial whose quote is found in the stored "
            "document text, over all link-days in the graph that scored the day",
            "first_read_day": FIRST_READ_DAY,
            "final_day": FINAL_DAY,
            "window": "the first 20 and the first 40 scored forward days by date; INCONCLUSIVE "
            "before 20 days or when a scored day has no link record",
            "multiplicity": "read at both 20 and 40 days with no adjustment for looking twice, "
            "the owner's rule as written",
            "trigger": "PASS supports the approved accuracy wording; a FAIL at a checkpoint "
            "withdraws it; it never supports a claim that Ripple predicts better than B1",
        },
        "sector_ranges": {
            "range": "the P40 baseline 80% range: B1 plus sigma times the frozen baseline "
            "10th and 90th percentiles, on scored name-days with a direct supplier link from "
            "the hub",
            "min_name_days": MIN_NAME_DAYS,
            "coverage": list(COVERAGE),
            "checkpoints": list(CHECKPOINTS),
            "label": SECTOR_RANGE_LABEL,
            "trigger": "PASS at a checkpoint allows ranges for direct suppliers of the hub "
            "centred on B1, never on links, labelled as above; a day-20 PASS is withdrawn if "
            "day 40 is not PASS; not PASS at day 40 ends this route; INCONCLUSIVE never allows",
        },
        "shadow": shadow_rules(),
    }


def scored_rows(rows: list[Json]) -> list[Json]:
    return sorted((r for r in rows if not r.get("thin")), key=lambda r: str(r.get("date")))


def _count(row: Json, key: str) -> int:
    value = row.get(key)
    return int(value) if isinstance(value, int) else 0


def quote_share(days: list[Json], links: list[Json]) -> tuple[int, int, float | None]:
    found = {str(r.get("date")): r for r in links}
    wanted = [found.get(str(d.get("date"))) for d in days]
    if any(r is None for r in wanted):
        return 0, 0, None
    present = [r for r in wanted if r is not None]
    shown = sum(_count(r, "links_shown") for r in present)
    backed = sum(_count(r, "links_quote_backed") for r in present)
    return shown, backed, backed / shown if shown else None


def _a_verdict(days: int, p_not_worse: float, top_ten: bool, share: float | None) -> str:
    if days < FIRST_READ_DAY or share is None:
        return INCONCLUSIVE
    if p_not_worse >= P_NOT_WORSE and top_ten and share >= QUOTE_BACKED_SHARE:
        return PASS
    return FAIL


def _clean(value: float) -> float | None:
    return None if math.isnan(value) else round(value, 4)


def option_a(days: list[Json], links: list[Json], label: str) -> Json:
    shown, backed, share = quote_share(days, links)
    if not days:
        return {"days": 0, label: INCONCLUSIVE, "links_shown": shown, "quote_backed_share": None}
    evaluation = summarise([day_score(r) for r in days])
    gains = gains_of(evaluation.days, RIPPLE_MODEL)
    p_not_worse = bootstrap(gains + NON_INFERIORITY_MARGIN)[0]
    ndcg_model = evaluation.mean_ndcg[RIPPLE_MODEL]
    ndcg_b1 = evaluation.mean_ndcg["B1"]
    return {
        "days": len(days),
        "spearman_gain_over_b1": _clean(float(gains.mean())),
        "bootstrap_p_not_worse_by_margin": _clean(p_not_worse),
        "ndcg10": _clean(ndcg_model),
        "ndcg10_b1": _clean(ndcg_b1),
        "links_shown": shown,
        "links_quote_backed": backed,
        "quote_backed_share": None if share is None else round(share, 4),
        label: _a_verdict(len(days), p_not_worse, ndcg_model >= ndcg_b1, share),
    }


def sector_ranges(days: list[Json], label: str) -> Json:
    covered = 0
    name_days = 0
    for row in ranges_of(days):
        base = row.get("baseline")
        part = base if isinstance(base, dict) else {}
        y = np.asarray(row.get("y") or [], dtype=np.float64)
        low = np.asarray(part.get("low") or [], dtype=np.float64)
        high = np.asarray(part.get("high") or [], dtype=np.float64)
        covered += int(np.sum((low <= y) & (y <= high)))
        name_days += int(y.size)
    coverage = covered / name_days if name_days else None
    if coverage is None or name_days < MIN_NAME_DAYS:
        verdict = INCONCLUSIVE
    else:
        verdict = PASS if COVERAGE[0] <= coverage <= COVERAGE[1] else FAIL
    return {
        "name_days": name_days,
        "coverage_80": None if coverage is None else round(coverage, 4),
        label: verdict,
    }


def _status(checkpoints: dict[str, dict[str, Json]], key: str) -> str:
    for size, note in ((FINAL_DAY, "final"), (FIRST_READ_DAY, "first read; day 40 decides")):
        found = checkpoints.get(str(size))
        if found is not None:
            return f"{found[key].get('verdict')} at day {size} ({note})"
    return f"no checkpoint yet (needs {FIRST_READ_DAY} scored forward days)"


def amendment_block(rows: list[Json], links: list[Json], quantiles: Json, extra: Json) -> Json:
    days = scored_rows(rows)
    checkpoints = {
        str(size): {
            "option_a": option_a(days[:size], links, "verdict"),
            "sector_ranges": sector_ranges(days[:size], "verdict"),
            "shadow": shadow_block(days[:size], links, quantiles),
        }
        for size in CHECKPOINTS
        if len(days) >= size
    }
    return {
        "registration": AMENDMENT_VERSION,
        "scored_days": len(days),
        "option_a": option_a(days, links, "running"),
        "sector_ranges": sector_ranges(days, "running"),
        "shadow_running": shadow_block(days, links, quantiles),
        "checkpoints": checkpoints,
        "option_a_status": _status(checkpoints, "option_a"),
        "sector_range_label_status": _status(checkpoints, "sector_ranges"),
        **extra,
    }
