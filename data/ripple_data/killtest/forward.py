from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

from ripple_contracts.models import Edge
from ripple_data.killtest.evaluate import (
    FAIL,
    MARGINAL,
    P_PLACEBO,
    PASS,
    VERDICT_MODELS,
    compare,
    rivals_of,
    score_day,
    summarise,
)
from ripple_data.killtest.fitting import phi_for
from ripple_data.killtest.graph import Graph
from ripple_data.killtest.metrics import spearman
from ripple_data.killtest.models import DayObs, DayScore, Fit, FloatArray, Options, Placebo
from ripple_data.killtest.ranges import Centres, centres, range_rows, range_test
from ripple_data.killtest.report import comparison_json, evaluation_json
from ripple_data.killtest.scenario import arm_points, arm_values, predict
from ripple_data.killtest.table import param_table

CHECKPOINTS = (20, 40)
FINAL_DAY = 40
PLACEBO_KINDS = ("random", "matched")


@dataclass(frozen=True)
class Frozen:
    fit: Fit
    quantiles: dict[str, list[float]]
    mappings: dict[str, list[dict[str, str]]]


def _placebo_draws(
    day: DayObs, ids: Sequence[str], edges: Sequence[Edge], fit: Fit, mappings: list[dict[str, str]]
) -> dict[str, object]:
    points = arm_points(param_table(fit), day.hub_day.hub, Options())
    base = spearman(arm_values(day, ids, edges, points["B1"])[0], day.y)
    rho: dict[str, list[float]] = {}
    for key in ("B2", "M"):
        rows = arm_values(day, ids, edges, points[key], mappings) if mappings else ()
        rho[key] = [spearman(r, day.y) for r in rows]
    body: dict[str, object] = {key: [round(v - base, 6) for v in rho[key]] for key in rho}
    for key, values in rho.items():
        body[f"mean_spearman_{key}"] = float(np.mean(values)) if values else None
    return body


def score_forward_day(
    day: DayObs,
    graph: Graph,
    edges: Sequence[Edge],
    frozen: Frozen,
    sigma: FloatArray,
    long_gaps: int,
) -> dict[str, object]:
    fit = frozen.fit
    predictions = predict(day, graph.ids, edges, param_table(fit), Options())
    scored = score_day(day, predictions, rivals_of(day, graph))
    found: Centres = centres(day, graph, fit, sigma)
    return {
        "hub": scored.hub,
        "date": scored.day.isoformat(),
        "score": round(scored.score, 4),
        "n_names": scored.n_names,
        "long_gaps": long_gaps,
        "spearman": scored.rho,
        "ndcg10": scored.ndcg,
        "hits": scored.hits,
        "tries": scored.tries,
        "frozen": {"kappa": fit.kappa, "phi_hub": phi_for(fit, day.hub_day.hub)},
        "placebo": {
            kind: _placebo_draws(day, graph.ids, edges, fit, frozen.mappings[kind])
            for kind in PLACEBO_KINDS
        },
        "range": range_rows(found, frozen.quantiles),
    }


def thin_row(day: DayObs) -> dict[str, object]:
    return {"hub": day.hub_day.hub, "date": day.hub_day.day.isoformat(), "thin": True}


def _numbers(body: object) -> dict[str, float]:
    if not isinstance(body, dict):
        return {}
    return {str(k): float(v) for k, v in body.items() if isinstance(v, int | float)}


def _counts(body: object) -> dict[str, int]:
    return {k: int(v) for k, v in _numbers(body).items()}


def day_score(row: dict[str, object]) -> DayScore:
    return DayScore(
        hub=str(row["hub"]),
        day=date.fromisoformat(str(row["date"])),
        score=float(str(row["score"])),
        n_names=int(str(row["n_names"])),
        rho=_numbers(row.get("spearman")),
        ndcg=_numbers(row.get("ndcg10")),
        hits=_counts(row.get("hits")),
        tries=_counts(row.get("tries")),
    )


def _placebo(rows: list[dict[str, object]], kind: str, model: str) -> tuple[Placebo, float]:
    parts = []
    means = []
    for row in rows:
        body = row.get("placebo")
        found = body.get(kind) if isinstance(body, dict) else None
        if isinstance(found, dict):
            parts.append(np.asarray(found.get(model) or [], dtype=np.float64))
            mean = found.get(f"mean_spearman_{model}")
            means.append(float(mean) if isinstance(mean, int | float) else np.nan)
    if not parts or any(p.size != parts[0].size for p in parts):
        return Placebo(np.empty(0)), float("nan")
    return Placebo(np.mean(np.vstack(parts), axis=0)), float(np.mean(means))


def forward_verdict(verdict: str, p_matched: float) -> str:
    if verdict in (PASS, MARGINAL) and not p_matched <= P_PLACEBO:
        return FAIL
    return verdict


def comparisons(
    rows: list[dict[str, object]], label: str = "verdict"
) -> dict[str, dict[str, object]]:
    evaluation = summarise([day_score(r) for r in rows])
    found = {}
    for model in VERDICT_MODELS:
        random, random_rho = _placebo(rows, "random", model)
        matched, matched_rho = _placebo(rows, "matched", model)
        comparison = compare(evaluation, model, random)
        body = comparison_json(comparison)
        del body["verdict"]
        p_matched = matched.p_value(comparison.gain) if matched.gains.size else float("nan")
        body["p_matched"] = None if np.isnan(p_matched) else round(p_matched, 4)
        body["matched_mean_gain"] = None if np.isnan(matched.mean) else round(matched.mean, 4)
        body["matched_p95_gain"] = None if np.isnan(matched.p95) else round(matched.p95, 4)
        body["placebo_mean_spearman"] = None if np.isnan(random_rho) else round(random_rho, 4)
        body["matched_mean_spearman"] = None if np.isnan(matched_rho) else round(matched_rho, 4)
        body[label] = forward_verdict(comparison.verdict, p_matched)
        found[model] = body
    return found


def ranges_of(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [part for r in rows if isinstance(part := r.get("range"), dict)]


def forward_block(rows: list[dict[str, object]], extra: dict[str, object]) -> dict[str, object]:
    scored = sorted((r for r in rows if not r.get("thin")), key=lambda r: str(r.get("date")))
    evaluation = summarise([day_score(r) for r in scored])
    checkpoints = {
        str(size): {
            "comparisons": comparisons(scored[:size]),
            "range_test": range_test(ranges_of(scored[:size])),
        }
        for size in CHECKPOINTS
        if len(scored) >= size
    }
    return {
        "set": "forward",
        "candidate_days": len(rows),
        "days_dropped_for_fewer_than_25_names": len(rows) - len(scored),
        "asian_name_days_with_next_session_over_5_days_later": sum(
            int(str(r.get("long_gaps", 0))) for r in scored
        ),
        "result": evaluation_json(evaluation, with_days=True),
        "comparisons": comparisons(scored, "running"),
        "range_test": range_test(ranges_of(scored)),
        "checkpoints": checkpoints,
        "variants": {},
        **extra,
    }
