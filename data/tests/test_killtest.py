import itertools
import math
from datetime import date, timedelta

import numpy as np
import pytest

from ripple_contracts.dists import Normal
from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.evaluate import (
    FAIL,
    INCONCLUSIVE,
    MARGINAL,
    PASS,
    bootstrap,
    compare,
    decide,
    development,
    summarise,
)
from ripple_data.killtest.fitting import (
    clustered_cov,
    design,
    fit_all,
    fit_phi,
    loo_kappas,
    shrunk_se,
)
from ripple_data.killtest.graph import Graph, build_graph, permutations
from ripple_data.killtest.metrics import direction_hits, ndcg, spearman, tie_discounts
from ripple_data.killtest.models import DayObs, FloatArray, HubDay, Options, Placebo
from ripple_data.killtest.params import fitted_params
from ripple_data.killtest.placebo import run_placebo
from ripple_data.killtest.table import fitted_table
from ripple_testing.data import make_edge

TRUE_KAPPA = {"supplier": 0.8, "customer": 0.4, "rival": 0.3}
HUBS = ("h0", "h1", "h2")
NAMES = tuple(f"n{i:02d}" for i in range(30))
IDS = [*HUBS, *NAMES]


def synthetic_edges(seed: int = 11) -> list[Edge]:
    rng = np.random.default_rng(seed)
    edges = []
    kinds = [EdgeType.SUPPLIER] * 10 + [EdgeType.CUSTOMER] * 6 + [EdgeType.RIVAL] * 6
    for hub in HUBS:
        chosen = rng.choice(len(NAMES), size=len(kinds), replace=False)
        for kind, index in zip(kinds, chosen, strict=True):
            exposure = float(rng.uniform(0.05, 0.5))
            edges.append(make_edge(hub, NAMES[index], kind, exposure, float(rng.uniform(0.6, 1))))
    return edges


def synthetic_graph(seed: int = 11) -> Graph:
    return build_graph(IDS, synthetic_edges(seed), 0.5)


def synthetic_days(graph: Graph, with_graph: bool, n_days: int = 36, seed: int = 5) -> list[DayObs]:
    rng = np.random.default_rng(seed)
    beta = rng.uniform(0.5, 1.5, len(NAMES))
    days = []
    for k in range(n_days):
        hub = HUBS[k % len(HUBS)]
        move = float(rng.choice([-1.0, 1.0]) * rng.uniform(3, 8))
        theta = 0.3 * move + float(rng.normal(0, 0.3))
        g = graph.channel(hub, NAMES, TRUE_KAPPA, 0.5, 3) * move if with_graph else 0.0
        y = beta * theta + g + rng.normal(0, 0.4, len(NAMES))
        days.append(
            DayObs(
                hub_day=HubDay(hub, date(2023, 1, 2) + timedelta(days=k), 4.0, move, theta, k < 4),
                names=NAMES,
                y=np.asarray(y, dtype=np.float64),
                beta_theme=beta,
                theta_target=np.full(len(NAMES), theta),
                asian=np.arange(len(NAMES)) % 5 == 0,
                hub_name=np.zeros(len(NAMES), dtype=np.bool_),
            )
        )
    return days


def _verdicts(graph: Graph, days: list[DayObs], draws: int) -> dict[str, str]:
    evaluation = summarise(development(days, graph, Options()))
    mappings = permutations(IDS, set(HUBS), draws, 20261204)
    placebo = run_placebo(days, [graph], Options(), None, mappings)
    return {m: compare(evaluation, m, placebo[m]).verdict for m in ("B2", "M")}


def test_known_kappa_world_passes_and_recovers_kappa() -> None:
    graph = synthetic_graph()
    days = synthetic_days(graph, with_graph=True)
    assert _verdicts(graph, days, 199)["M"] == PASS
    fit = fit_all(days, graph)
    for kind, value in TRUE_KAPPA.items():
        assert fit.kappa[kind] == pytest.approx(value, abs=0.1)
        assert 0 < fit.kappa_se[kind] < 0.2
    assert fit.phi_pooled == pytest.approx(0.3, abs=0.05)
    params = fitted_params(fitted_table(fit))
    assert {p.name for p in params} >= {"kappa_supplier", "phi_theme:h0", "phi_theme_pooled"}


def test_world_without_graph_effect_fails_on_18_of_20_seeds() -> None:
    graph = synthetic_graph()
    fails = {"B2": 0, "M": 0}
    for seed in range(20):
        days = synthetic_days(graph, with_graph=False, seed=100 + seed)
        for model, verdict in _verdicts(graph, days, 199).items():
            fails[model] += verdict == FAIL
        if seed < 3:
            fit = fit_all(days, graph)
            assert all(v == pytest.approx(0.0, abs=0.05) for v in fit.kappa.values())
    assert fails["M"] >= 18
    assert fails["B2"] >= 18


def test_too_few_days_is_inconclusive() -> None:
    graph = synthetic_graph()
    days = synthetic_days(graph, with_graph=True, n_days=6)
    evaluation = summarise(development(days, graph, Options()))
    assert len(evaluation.days) == 6
    assert compare(evaluation, "M", None).verdict == INCONCLUSIVE
    assert development(days[:2], graph, Options()) == []
    assert summarise([]).mean_rho == {}


def test_leave_one_out_kappas_match_direct_refits() -> None:
    graph = synthetic_graph()
    days = synthetic_days(graph, with_graph=True, n_days=8)
    fast = loo_kappas(days, graph, Options().types)
    for position in (0, 5):
        slow = fit_all(days[:position] + days[position + 1 :], graph).kappa
        assert fast[position] == pytest.approx(slow)


def test_clustered_errors_match_the_sandwich_formula() -> None:
    graph = synthetic_graph()
    days = synthetic_days(graph, with_graph=True, n_days=10)
    blocks = [design(d, graph, Options().types) for d in days]
    x = np.vstack([b[0] for b in blocks])
    u = np.concatenate([b[1] for b in blocks])
    coef = np.linalg.lstsq(x, u, rcond=None)[0]
    bread = np.linalg.inv(x.T @ x)
    meat = sum(
        np.outer(b[0].T @ (b[1] - b[0] @ coef), b[0].T @ (b[1] - b[0] @ coef)) for b in blocks
    )
    scale = 10 / 9 * (x.shape[0] - 1) / (x.shape[0] - 3)
    assert clustered_cov(blocks, coef) == pytest.approx(scale * bread @ meat @ bread)


def test_spearman_hand_cases() -> None:
    a = np.array([1.0, 2.0, 3.0, 4.0])
    assert spearman(a, a) == pytest.approx(1.0)
    assert spearman(a, -a) == pytest.approx(-1.0)
    assert spearman(np.zeros(4), a) == 0.0
    assert spearman(np.array([1.0]), np.array([2.0])) == 0.0
    tied = spearman(np.array([0.0, 0.0, 1.0]), np.array([1.0, 2.0, 3.0]))
    assert tied == pytest.approx(math.sqrt(3) / 2)


def _plain_ndcg(order: tuple[int, ...], realised: FloatArray) -> float:
    gains = np.abs(realised)
    disc = 1 / np.log2(np.arange(2, len(order) + 2))
    disc[10:] = 0
    return float(gains[list(order)] @ disc) / float(np.sort(gains)[::-1] @ disc)


def test_ndcg_hand_cases_and_tie_averaging() -> None:
    realised = np.array([3.0, 2.0, 1.0])
    assert ndcg(realised, realised) == pytest.approx(1.0)
    expected = (1 + 2 / math.log2(3) + 3 / 2) / (3 + 2 / math.log2(3) + 1 / 2)
    assert ndcg(np.array([1.0, 2.0, 3.0]), realised) == pytest.approx(expected)
    assert ndcg(realised, np.zeros(3)) == 0.0
    shared = (1 + 1 / math.log2(3)) / 2
    tied = (3 * shared + 1 * shared + 2 * 0.5) / (3 + 2 / math.log2(3) + 0.5)
    assert ndcg(np.array([1.0, 1.0, 0.0]), np.array([3.0, 1.0, 2.0])) == pytest.approx(tied)
    y = np.array([4.0, -1.0, 2.5, 0.5])
    prediction = np.array([0.0, 2.0, 0.0, 0.0])
    orders = [o for o in itertools.permutations(range(4)) if o[0] == 1]
    average = np.mean([_plain_ndcg(o, y) for o in orders])
    assert ndcg(prediction, y) == pytest.approx(average)
    assert ndcg(np.zeros(4), y) == pytest.approx(
        np.mean([_plain_ndcg(o, y) for o in itertools.permutations(range(4))])
    )
    many = tie_discounts(np.zeros(12))
    assert many == pytest.approx(np.full(12, sum(1 / math.log2(k + 1) for k in range(1, 11)) / 12))


def test_direction_hits_count_zero_predictions_as_misses() -> None:
    prediction = np.array([2.0, -1.0, 0.0, 3.0])
    realised = np.array([1.0, 1.0, 5.0, 2.0])
    include = np.array([True, True, True, False])
    assert direction_hits(prediction, realised, include) == (1, 3)


def test_bootstrap_is_seed_stable() -> None:
    gains = np.array([0.1, -0.05, 0.2, 0.0, 0.07])
    assert bootstrap(gains) == bootstrap(gains)
    assert bootstrap(np.full(5, 0.1))[0] == 1.0
    assert bootstrap(gains, draws=500, seed=1) != bootstrap(gains, draws=500, seed=2)


def test_verdict_rules_need_the_placebo() -> None:
    assert decide(0.06, 0.95, 0.5, 0.4, 0.01) == PASS
    assert decide(0.06, 0.95, 0.5, 0.4, 0.2) == FAIL
    assert decide(0.06, 0.95, 0.3, 0.4, 0.01) == MARGINAL
    assert decide(0.01, 0.95, 0.5, 0.4, 0.05) == MARGINAL
    assert decide(-0.01, 0.2, 0.5, 0.4, 0.01) == FAIL
    assert decide(0.06, 0.95, 0.5, 0.4, math.nan) == FAIL
    placebo = Placebo(np.array([0.0, 0.01, 0.03, 0.05]))
    assert placebo.p_value(0.03) == pytest.approx(3 / 5)
    assert placebo.p_value(0.2) == pytest.approx(1 / 5)
    assert math.isnan(Placebo(np.empty(0)).mean)
    assert math.isnan(Placebo(np.empty(0)).p95)


def test_relabelled_graph_matches_relabelled_edges() -> None:
    edges = synthetic_edges()
    graph = build_graph(IDS, edges, 0.5)
    [mapping] = permutations(IDS, set(HUBS), 1, 3)
    moved = [
        e.model_copy(
            update={"src_id": mapping.get(e.src_id, e.src_id), "dst_id": mapping[e.dst_id]}
        )
        for e in edges
    ]
    expected = build_graph(IDS, moved, 0.5)
    relabelled = graph.relabelled(mapping)
    for kind in Options().types:
        assert relabelled.strength[kind] == pytest.approx(expected.strength[kind])
    assert relabelled.supplier_share == pytest.approx(expected.supplier_share)
    assert set(mapping) == set(NAMES)


def test_subset_and_b2() -> None:
    edges = synthetic_edges()
    graph = build_graph(IDS, edges, 0.5)
    day = synthetic_days(graph, with_graph=True, n_days=1)[0]
    keep = np.array([i % 2 == 0 for i in range(len(NAMES))])
    assert len(day.subset(keep).names) == 15
    supplier = next(e for e in edges if e.type == EdgeType.SUPPLIER)
    assert graph.b2(supplier.src_id, (supplier.dst_id,))[0] == pytest.approx(supplier.exposure_mean)
    assert build_graph(["a"], edges, 0.5).strength["supplier"].sum() == 0


def test_fitted_params_skip_non_finite_values() -> None:
    graph = synthetic_graph()
    fit = fit_all(synthetic_days(graph, with_graph=True, n_days=4), graph)
    broken = fit.__class__(**{**fit.__dict__, "phi_pooled_se": math.nan})
    assert "phi_theme_pooled" not in [p.name for p in fitted_params(fitted_table(broken))]


def test_a_fit_without_its_statistics_is_refused() -> None:
    graph = synthetic_graph()
    fit = fit_all(synthetic_days(graph, with_graph=True, n_days=4), graph)
    with pytest.raises(DataError, match="kappa"):
        fitted_table(fit.__class__(**{**fit.__dict__, "kappa_se": {}}))
    with pytest.raises(DataError, match="0 days"):
        fitted_table(fit.__class__(**{**fit.__dict__, "n_days": 0}))


def test_phi_is_shrunk_towards_the_pooled_slope_with_its_own_error() -> None:
    graph = synthetic_graph()
    days = synthetic_days(graph, with_graph=True, n_days=9)
    a = np.array([d.hub_day.ar_hub for d in days])
    theta = np.array([d.hub_day.theta for d in days])
    pooled = float(a @ theta / (a @ a))
    fit = fit_phi(days)
    assert fit.pooled == pytest.approx(pooled)
    for hub in HUBS:
        mask = np.array([d.hub_day.hub == hub for d in days])
        own = float(a[mask] @ theta[mask] / (a[mask] @ a[mask]))
        n = int(mask.sum())
        assert fit.phi[hub] == pytest.approx((n * own + 5 * pooled) / (n + 5))
        assert fit.phi[hub] != pytest.approx(own)
        own_var = float(np.sum((theta[mask] - own * a[mask]) ** 2) / (n - 1) / (a[mask] @ a[mask]))
        w = n / (n + 5)
        var = w**2 * own_var + (1 - w) ** 2 * fit.pooled_se**2 + 2 * w * (1 - w) * fit.pooled_se**2
        assert fit.se[hub] == pytest.approx(math.sqrt(var))
    assert shrunk_se(1, math.nan, 0.2) == pytest.approx(0.2)


def test_clipped_kappa_is_written_as_its_unclipped_mean() -> None:
    graph = synthetic_graph()
    fit = fit_all(synthetic_days(graph, with_graph=False, seed=101), graph)
    clipped = [t for t, v in fit.kappa.items() if v == 0.0]
    assert clipped
    params = {p.name: p for p in fitted_params(fitted_table(fit))}
    for kind in clipped:
        dist = params[f"kappa_{kind}"].dist
        assert isinstance(dist, Normal)
        mu = dist.params.mu
        assert mu == pytest.approx(fit.kappa_raw[kind])
        assert mu < 0
        assert "truncated at 0" in params[f"kappa_{kind}"].note
