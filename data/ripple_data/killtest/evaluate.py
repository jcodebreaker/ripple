import math
from collections.abc import Sequence

import numpy as np

from ripple_contracts.models import Edge
from ripple_data.killtest.fitting import fit_phi, loo_kappas
from ripple_data.killtest.graph import Graph
from ripple_data.killtest.metrics import direction_hits, ndcg, spearman
from ripple_data.killtest.models import (
    BoolArray,
    Comparison,
    DayObs,
    DayScore,
    Evaluation,
    Fit,
    FloatArray,
    Options,
    Placebo,
)
from ripple_data.killtest.scenario import predict
from ripple_data.killtest.table import param_table

MODELS = ("B1", "B2", "M", "B1*")
VERDICT_MODELS = ("B2", "M")
MIN_DAYS = 15
MIN_TRAINING_DAYS = 3
RHO_GAIN = 0.05
P_BETTER = 0.90
P_PLACEBO = 0.05
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_SEED = 20261204
PASS, MARGINAL, FAIL, INCONCLUSIVE = "PASS", "MARGINAL", "FAIL", "INCONCLUSIVE"
RIVAL_KEY = "M_rivals"


def rivals_of(day: DayObs, graph: Graph) -> BoolArray:
    return np.asarray(graph.first_hop(day.hub_day.hub, day.names)["rival"] != 0, dtype=np.bool_)


def score_day(day: DayObs, predictions: dict[str, FloatArray], rivals: BoolArray) -> DayScore:
    hits: dict[str, int] = {}
    tries: dict[str, int] = {}
    for model, values in predictions.items():
        hits[model], tries[model] = direction_hits(values, day.y, ~rivals)
    hits[RIVAL_KEY], tries[RIVAL_KEY] = direction_hits(predictions["M"], day.y, rivals)
    return DayScore(
        hub=day.hub_day.hub,
        day=day.hub_day.day,
        score=day.hub_day.score,
        n_names=len(day.names),
        rho={m: spearman(v, day.y) for m, v in predictions.items()},
        ndcg={m: ndcg(v, day.y) for m, v in predictions.items()},
        hits=hits,
        tries=tries,
    )


def loo_fits(days: list[DayObs], graph: Graph, options: Options) -> list[Fit]:
    kappas = loo_kappas(days, graph, options.types)
    fits = []
    for position, kappa in enumerate(kappas):
        phi = fit_phi(days[:position] + days[position + 1 :])
        fits.append(
            Fit(kappa, {}, {}, phi.phi, phi.se, phi.n, phi.pooled, phi.pooled_se, len(days) - 1)
        )
    return fits


def development(
    days: list[DayObs],
    graph: Graph,
    edges: Sequence[Edge],
    options: Options,
    scored: list[bool] | None = None,
) -> list[DayScore]:
    if len(days) < MIN_TRAINING_DAYS:
        return []
    keep = scored or [True] * len(days)
    fits = loo_fits(days, graph, options)
    return [
        score_day(
            day, predict(day, graph.ids, edges, param_table(fit), options), rivals_of(day, graph)
        )
        for day, fit, wanted in zip(days, fits, keep, strict=True)
        if wanted
    ]


def bootstrap(
    gains: FloatArray, draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED
) -> tuple[float, float, float]:
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, gains.size, size=(draws, gains.size))
    means = gains[picks].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(np.mean(means > 0)), float(low), float(high)


def decide(
    gain: float, p_better: float, ndcg_model: float, ndcg_b1: float, p_placebo: float
) -> str:
    if gain <= 0 or not p_placebo <= P_PLACEBO:
        return FAIL
    if gain >= RHO_GAIN and p_better >= P_BETTER and ndcg_model >= ndcg_b1:
        return PASS
    return MARGINAL


def _hit_rates(scores: list[DayScore]) -> dict[str, float]:
    rates = {}
    for key in (*MODELS, RIVAL_KEY):
        tries = sum(s.tries.get(key, 0) for s in scores)
        rates[key] = sum(s.hits.get(key, 0) for s in scores) / tries if tries else math.nan
    return rates


def summarise(scores: list[DayScore]) -> Evaluation:
    if not scores:
        return Evaluation(scores, {}, {}, {})
    mean_rho = {m: float(np.mean([s.rho[m] for s in scores])) for m in MODELS}
    mean_ndcg = {m: float(np.mean([s.ndcg[m] for s in scores])) for m in MODELS}
    return Evaluation(scores, mean_rho, mean_ndcg, _hit_rates(scores))


def gains_of(scores: list[DayScore], model: str) -> FloatArray:
    return np.array([s.rho[model] - s.rho["B1"] for s in scores], dtype=np.float64)


def compare(evaluation: Evaluation, model: str, placebo: Placebo | None) -> Comparison:
    if len(evaluation.days) < MIN_DAYS:
        nan = math.nan
        return Comparison(model, INCONCLUSIVE, nan, nan, (nan, nan), nan, nan, nan, nan, nan)
    gains = gains_of(evaluation.days, model)
    p_better, low, high = bootstrap(gains)
    gain = float(gains.mean())
    p_placebo = placebo.p_value(gain) if placebo is not None else math.nan
    ndcg_model, ndcg_b1 = evaluation.mean_ndcg[model], evaluation.mean_ndcg["B1"]
    return Comparison(
        model=model,
        verdict=decide(gain, p_better, ndcg_model, ndcg_b1, p_placebo),
        gain=gain,
        p_better=p_better,
        interval=(low, high),
        ndcg_model=ndcg_model,
        ndcg_b1=ndcg_b1,
        placebo_mean=placebo.mean if placebo is not None else math.nan,
        placebo_p95=placebo.p95 if placebo is not None else math.nan,
        p_placebo=p_placebo,
    )
