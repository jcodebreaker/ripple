import math
from dataclasses import dataclass, field
from datetime import datetime

from ripple_contracts.models import ModelParam
from ripple_data.killtest.blocks import Block
from ripple_data.killtest.dataset import REGISTERED, DaySets
from ripple_data.killtest.evaluate import MIN_DAYS, P_BETTER, P_PLACEBO, RHO_GAIN
from ripple_data.killtest.models import Comparison, Evaluation
from ripple_data.killtest.placebo import PLACEBO_DRAWS, PLACEBO_SEED

VERSION = "7.4 v2"
INTEGRITY = (
    "Before the holdout was scored, builder A checked every kill-test run, script and test "
    "it had executed: all of them computed predictions and metrics only on the 40 development "
    "days (version 1 picked the 40 highest scores and found no thin day, so it never observed "
    "another candidate) or on synthetic data. The reviewer's scripts that were checked "
    "(indep.py, evalx.py, placebo.py, diag2.py, diag3.py) use the same 40 days. The other "
    "candidates had only their hub-move selection scores computed."
)
LIMITATIONS = [
    "The latest edge versions are applied to past dates, so today's graph is used to explain "
    "older moves.",
    "Prices come from yfinance, an unofficial source; they are prototype data.",
    "Holdout shocks are smaller than development shocks (scores 3.0 to about 4.7), so a real "
    "effect may look weaker there.",
    "Earnings days of companies that are not hubs are not excluded; their dates are not in "
    "the seed.",
    "SOXX holds the hubs, so phi for nvda and tsmc is partly mechanical. It cannot change B1's "
    "ranking within a day, but it overstates the size of the theme channel.",
]
VARIANT_LABELS = {
    "first_hop_only": "M with first hop only",
    "suppliers_only": "M with supplier links only",
    "customers_only": "M with customer links only",
    "rivals_only": "M with rival links only",
    "theme_off": "M without the theme term",
    "other_hubs_removed": "Other hubs removed from the scored set on every day",
    "asian_names_excluded": "Asian names excluded",
    "alpha_1": "Exposure exponent alpha = 1.0",
    "excluding_hub_earnings_days": "Excluding the hub's earnings days",
}


@dataclass(frozen=True)
class KillReport:
    generated_at: datetime
    sets: DaySets
    development: Block
    holdout: dict[str, object] | None
    forward: dict[str, object]
    params: list[ModelParam]
    edge_count: int
    amendment: dict[str, object] = field(default_factory=dict)
    judged: dict[str, object] = field(default_factory=dict)


def clean(value: float, digits: int = 4) -> float | None:
    return None if math.isnan(value) else round(value, digits)


def comparison_json(comparison: Comparison, with_verdict: bool = True) -> dict[str, object]:
    body: dict[str, object] = {
        "spearman_gain_over_b1": clean(comparison.gain),
        "bootstrap_p_better": clean(comparison.p_better),
        "bootstrap_gain_interval_95": [clean(v) for v in comparison.interval],
        "ndcg10": clean(comparison.ndcg_model),
        "ndcg10_b1": clean(comparison.ndcg_b1),
    }
    if with_verdict:
        body["verdict"] = comparison.verdict
        body["placebo_mean_gain"] = clean(comparison.placebo_mean)
        body["placebo_p95_gain"] = clean(comparison.placebo_p95)
        body["p_placebo"] = clean(comparison.p_placebo)
    return body


def evaluation_json(evaluation: Evaluation, with_days: bool) -> dict[str, object]:
    body: dict[str, object] = {
        "n_days": len(evaluation.days),
        "mean_spearman": {k: clean(v) for k, v in evaluation.mean_rho.items()},
        "mean_ndcg10": {k: clean(v) for k, v in evaluation.mean_ndcg.items()},
        "direction_hit_rate_top10": {k: clean(v) for k, v in evaluation.hit_rate.items()},
    }
    if with_days:
        body["days"] = [
            {
                "hub": d.hub,
                "date": d.day.isoformat(),
                "score": round(d.score, 3),
                "n_names": d.n_names,
                "spearman": {k: round(v, 4) for k, v in d.rho.items()},
                "ndcg10": {k: round(v, 4) for k, v in d.ndcg.items()},
            }
            for d in evaluation.days
        ]
    return body


def block_json(block: Block) -> dict[str, object]:
    return {
        "set": block.name,
        "candidate_days": block.candidates,
        "days_dropped_for_fewer_than_25_names": block.thin,
        "asian_name_days_with_next_session_over_5_days_later": block.long_gaps,
        "result": evaluation_json(block.evaluation, with_days=True),
        "comparisons": {m: comparison_json(c) for m, c in block.comparisons.items()},
        "checkpoints": {
            str(size): {m: comparison_json(c) for m, c in found.items()}
            for size, found in block.checkpoints.items()
        },
        "variants": {
            key: {
                "label": VARIANT_LABELS[key],
                **evaluation_json(result.evaluation, with_days=False),
                "comparisons": {
                    m: comparison_json(c, with_verdict=False) for m, c in result.comparisons.items()
                },
            }
            for key, result in block.variants.items()
        },
    }


def rules_json(threshold: float) -> dict[str, object]:
    return {
        "spearman_gain": RHO_GAIN,
        "bootstrap_probability": P_BETTER,
        "ndcg": "mean NDCG@10 of the model at least that of B1",
        "p_placebo": P_PLACEBO,
        "placebo_draws": PLACEBO_DRAWS,
        "placebo_seed": PLACEBO_SEED,
        "min_days": MIN_DAYS,
        "hub_score_threshold_used": threshold,
        "primary": "B2 against B1 on the holdout",
        "secondary": "M against B1 on the holdout",
    }


def report_json(report: KillReport) -> dict[str, object]:
    return {
        "version": VERSION,
        "generated_at": report.generated_at.isoformat(),
        "registered": REGISTERED.isoformat(),
        "version_1": "kill_test_v1.json (MARGINAL, frozen; counts as not passed, P24)",
        "rules": rules_json(report.sets.threshold),
        "day_sets": {
            "development": len(report.sets.development),
            "holdout": len(report.sets.holdout),
            "forward": len(report.sets.forward),
        },
        "current_edges": report.edge_count,
        "holdout": report.holdout,
        "development_exploratory": block_json(report.development),
        "forward": report.forward,
        "forward_v2_2": report.amendment,
        "forward_judged": report.judged,
        "fitted_parameters": [p.model_dump(mode="json") for p in report.params],
        "limitations": LIMITATIONS,
    }
