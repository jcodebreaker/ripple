import math
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.arms import propagation
from ripple_data.killtest.blocks import VARIANTS, Variant
from ripple_data.killtest.graph import permutations
from ripple_data.killtest.models import DayObs, Fit, FloatArray, HubDay, Options
from ripple_data.killtest.scenario import check_day, hub_scenario, point_set, predict
from ripple_data.killtest.table import param_table
from ripple_engine.backtest import compile_scenario
from ripple_testing.data import make_edge
from ripple_testing.goldens.core import Json, differences

HUBS = ("h0", "h1")
NAMES = tuple(f"n{i:02d}" for i in range(16))
IDS = (*HUBS, *NAMES)
KINDS = (EdgeType.SUPPLIER, EdgeType.CUSTOMER, EdgeType.RIVAL)
KAPPA = {"supplier": 0.8, "customer": 0.5, "rival": 0.3}
PHI = {"h0": 0.35, "h1": 0.25}
FIT = Fit(KAPPA, {}, {}, PHI, {}, {}, 0.3, math.nan, 8)
CASES = {"registered": Variant(), **VARIANTS}


def _edges(seed: int = 3) -> list[Edge]:
    rng = np.random.default_rng(seed)
    edges = []
    for src in IDS:
        for i, dst in enumerate(rng.choice(NAMES, size=6, replace=False)):
            if dst != src:
                kind = KINDS[i % len(KINDS)] if src in HUBS else KINDS[int(rng.integers(3))]
                exposure, p = float(rng.uniform(0.05, 0.6)), float(rng.uniform(0.5, 1.0))
                edges.append(make_edge(src, str(dst), kind, exposure, p))
    return edges


def _day(k: int, rng: np.random.Generator) -> DayObs:
    move = float(rng.choice([-1.0, 1.0]) * rng.uniform(2, 6))
    hub, other = HUBS[k % 2], HUBS[1 - k % 2]
    names = (*NAMES, other)
    return DayObs(
        hub_day=HubDay(hub, date(2024, 3, 1) + timedelta(days=k), 4.0, move, 0.3 * move, k < 2),
        names=names,
        y=rng.normal(0, 1, len(names)),
        beta_theme=rng.uniform(0.5, 1.5, len(names)),
        theta_target=np.full(len(names), 0.3 * move),
        asian=np.arange(len(names)) % 4 == 0,
        hub_name=np.array([n in HUBS for n in names]),
    )


def _days(variant: Variant, n_days: int = 8, seed: int = 4) -> list[DayObs]:
    rng = np.random.default_rng(seed)
    days = [_day(k, rng) for k in range(n_days)]
    chooser, wanted = variant.names, variant.days
    days = days if chooser is None else [d.subset(chooser(d)) for d in days]
    return days if wanted is None else [d for d in days if wanted(d)]


def _json(values: dict[str, FloatArray]) -> Json:
    return {arm: v.tolist() for arm, v in values.items()}


def _walk(edges: list[Edge], options: Options) -> tuple[FloatArray, FloatArray]:
    index = {n: i for i, n in enumerate(IDS)}
    walk, share = np.zeros((len(IDS), len(IDS))), np.zeros((len(IDS), len(IDS)))
    for e in edges:
        dst, src = index[e.dst_id], index[e.src_id]
        if e.type.value in options.types:
            sign = 2 * e.sign_prior - 1
            walk[dst, src] += (
                KAPPA[e.type.value] * sign * e.p_exists * e.exposure_mean**options.alpha
            )
        if e.type == EdgeType.SUPPLIER:
            share[dst, src] += e.exposure_mean
    return walk, share


def _expected(day: DayObs, edges: list[Edge], options: Options) -> dict[str, FloatArray]:
    walk, share = _walk(edges, options)
    hub, move = IDS.index(day.hub_day.hub), day.hub_day.ar_hub
    step = walk[:, hub].copy()
    total = step.copy()
    walk[hub, :], walk[:, hub] = 0.0, 0.0
    for hop in range(1, options.hops):
        step = walk @ step
        total += options.delta**hop * step
    rows = [IDS.index(n) for n in day.names]
    b1 = day.beta_theme * PHI[day.hub_day.hub] * move
    g = total[rows] * move
    return {
        "B1": b1,
        "B2": share[rows, hub] * move,
        "M": b1 + g if options.theme else g,
        "B1*": day.beta_theme * day.theta_target,
    }


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_core_predicts_the_written_out_kill_test_model(name: str) -> None:
    edges, options = _edges(), CASES[name].options
    moved: set[str] = set()
    for day in _days(CASES[name]):
        found = predict(day, IDS, edges, param_table(FIT), options)
        assert not differences(_json(_expected(day, edges, options)), _json(found))
        moved |= {arm for arm, values in found.items() if np.any(values != 0.0)}
    assert moved == {"B1", "B2", "M", "B1*"}


def test_a_hand_worked_day() -> None:
    edges = [
        make_edge("h0", "n00", EdgeType.SUPPLIER, 0.25, 1.0),
        make_edge("n00", "n01", EdgeType.CUSTOMER, 0.04, 0.5),
        make_edge("h0", "n02", EdgeType.RIVAL, 0.09, 1.0),
        make_edge("n01", "h0", EdgeType.SUPPLIER, 0.16, 1.0),
    ]
    names = ("n00", "n01", "n02")
    day = DayObs(
        hub_day=HubDay("h0", date(2024, 3, 1), 4.0, 2.0, 0.6, False),
        names=names,
        y=np.zeros(3),
        beta_theme=np.ones(3),
        theta_target=np.full(3, 0.6),
        asian=np.zeros(3, dtype=np.bool_),
        hub_name=np.zeros(3, dtype=np.bool_),
    )
    found = predict(day, IDS, edges, param_table(FIT), Options())
    assert found["B1"] == pytest.approx([0.7, 0.7, 0.7])
    assert found["B2"] == pytest.approx([0.5, 0.0, 0.0])
    assert found["M"] == pytest.approx([1.42, 0.7126, 0.664])


def test_a_day_refuses_self_links_repeated_links_and_a_scored_hub() -> None:
    day, edges = _days(Variant())[0], _edges()
    hub = day.hub_day.hub
    for bad in ([*edges, edges[0]], [*edges, make_edge("n01", "n01", KINDS[0], 0.1, 0.9)]):
        with pytest.raises(DataError):
            predict(day, IDS, bad, param_table(FIT), Options())
    with pytest.raises(DataError, match="hub scored True"):
        check_day(replace(day, names=(*day.names[:-1], hub)), edges)


def _moved(edges: list[Edge], mapping: dict[str, str]) -> list[Edge]:
    def at(entity_id: str) -> str:
        return mapping.get(entity_id, entity_id)

    return [
        make_edge(at(e.src_id), at(e.dst_id), e.type, e.exposure_mean, e.p_exists) for e in edges
    ]


def test_placebo_relabelling_as_a_gather_equals_relabelled_scenarios() -> None:
    edges, day = _edges(), _days(Variant())[1]
    arm, options = propagation(Options()), Options()
    mappings = permutations(list(IDS), set(HUBS), 6, 7)
    kappas = [{k: 0.2 + 0.1 * draw + 0.05 * i for i, k in enumerate(KINDS)} for draw in range(6)]
    points = point_set(kappas, [0.4] * len(kappas), arm, options)
    compiled = compile_scenario(hub_scenario(day, IDS, edges, arm), arm)
    gathered = compiled.evaluate(points, compiled.relabel(mappings))
    for draw, mapping in enumerate(mappings):
        moved = compile_scenario(hub_scenario(day, IDS, _moved(edges, mapping), arm), arm)
        direct = moved.evaluate(point_set([kappas[draw]], [0.4], arm, options))[0]
        assert not differences(direct.tolist(), gathered[draw].tolist())
    assert differences(gathered[0].tolist(), compiled.evaluate(points)[0].tolist())
