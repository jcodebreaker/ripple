from dataclasses import replace

import numpy as np
import pytest

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge, ScenarioSpec
from ripple_engine.arrays import FloatArray
from ripple_engine.backtest import (
    Arm,
    Channel,
    HubScenario,
    LinkKind,
    Points,
    Registry,
    compile_scenario,
)
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels import pass_through
from ripple_engine.kernels.hub_reaction import observed_move
from ripple_engine.kernels.sector import sector_exposure
from ripple_engine.params.draws import Draws
from ripple_engine.params.registry import LEGACY, SignRule
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import channel_context, primary
from ripple_testing.data import make_edge

SUPPLIER, CUSTOMER, RIVAL = EdgeType.SUPPLIER, EdgeType.CUSTOMER, EdgeType.RIVAL
KAPPA = {SUPPLIER: 0.8, CUSTOMER: 0.5, RIVAL: 0.3}
IDS = ("h", "a", "b", "c")
NAMES = ("a", "b", "c")
EDGES = (
    make_edge("h", "a", SUPPLIER, 0.25, 0.8),
    make_edge("h", "b", CUSTOMER, 0.16, 0.9),
    make_edge("a", "c", RIVAL, 0.36, 0.7),
    make_edge("b", "c", SUPPLIER, 0.09, 0.6),
)
BETA = np.array([1.2, 0.8, 0.5])
MOVE = -4.0
BOTH: tuple[Channel, ...] = ("sector", "links")


def _arm(sign: SignRule = "from_input", hops: int = 2, channels: tuple[Channel, ...] = BOTH) -> Arm:
    kinds = tuple(LinkKind(id=k, kappa=f"kappa_{k}", sign=sign) for k in KAPPA)
    registry = Registry(link_kinds=kinds, templates={}, hops=hops)
    return Arm(registry=registry, channels=tuple(c for c in BOTH if c in channels))


def _points(rows: int = 1, phi: float | None = 0.3) -> Points:
    kappas = {f"kappa_{k}": np.full(rows, v) for k, v in KAPPA.items()}
    return Points(kappas, None if phi is None else np.full(rows, phi), alpha=0.5, delta=0.5)


def _scenario(edges: tuple[Edge, ...] = EDGES) -> HubScenario:
    return HubScenario(IDS, "h", edges, NAMES, BETA, MOVE)


def _values(arm: Arm, points: Points | None = None) -> FloatArray:
    found: FloatArray = compile_scenario(_scenario(), arm).evaluate(points or _points())
    return found


def _point_draws(model: Model, draws: Draws) -> Draws:
    edges = model.layout.edges
    signs = [
        1.0 if LEGACY.link_kind(e.type).sign == "same" else 2.0 * e.sign_prior - 1.0 for e in edges
    ]
    network = replace(draws.params.network, multiplier=np.ones(1))
    return replace(
        draws,
        exposure=np.array([[e.exposure_mean for e in edges]]),
        exists=np.array([[e.p_exists for e in edges]]),
        sign=np.array([signs]),
        params=replace(draws.params, network=network),
    )


def test_evaluate_is_the_products_sector_and_link_moves(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = _point_draws(model, mean_draws(model))
    layout, network = model.layout, draws.params.network
    shock = primary(model, channel_context(model, draws), pass_through.edge_weights(layout, draws))
    assert not np.any(shock.demand)
    names = tuple(n for i, n in enumerate(layout.node_ids) if i != layout.hub)
    rows = [layout.index(n) for n in names]
    hub = layout.node_ids[layout.hub]
    scenario = HubScenario(
        layout.node_ids, hub, layout.edges, names, layout.beta_theme[rows], float(shock.r1[0])
    )
    kappas = {k.kappa: network.kappas[k.id] for k in LEGACY.link_kinds}
    points = Points(
        kappas, draws.params.reaction.phi, float(network.alpha[0]), float(network.delta_hop[0])
    )
    arm = Arm(registry=LEGACY, channels=BOTH)
    found = compile_scenario(scenario, arm).evaluate(points)
    betas = sector_exposure(layout.beta_theme, layout.hub)[None, :]
    assert np.array_equal(found, (betas * shock.f1[:, None] + shock.g)[:, rows])


def test_the_observed_move_is_the_impulse_on_every_row() -> None:
    assert np.array_equal(observed_move(-2.5, 3), np.full(3, -2.5))


def test_one_hop_from_input_and_same_signs_scale_by_the_sign_prior() -> None:
    same = _values(_arm("same", 1, ("links",)))
    given = _values(_arm("from_input", 1, ("links",)))
    assert same[0, 0] == pytest.approx(0.8 * 0.25**0.5 * 0.8 * MOVE)
    assert given[0, 0] == pytest.approx((2 * 0.95 - 1) * same[0, 0])
    assert given[0, 1] == pytest.approx((2 * 0.85 - 1) * same[0, 1])
    assert same[0, 2] == 0.0


def test_channels_add_the_sector_move_to_the_link_moves() -> None:
    sector = _values(_arm(channels=("sector",)))
    links = _values(_arm(channels=("links",)))
    assert np.array_equal(sector[0], BETA * (0.3 * MOVE))
    assert links[0, 2] != 0.0
    assert np.array_equal(_values(_arm()), sector + links)


def _swapped() -> tuple[Edge, ...]:
    swap = {"a": "b", "b": "a"}
    return tuple(
        make_edge(
            swap.get(e.src_id, e.src_id),
            swap.get(e.dst_id, e.dst_id),
            e.type,
            e.exposure_mean,
            e.p_exists,
        )
        for e in EDGES
    )


def test_a_relabelling_reads_each_row_at_its_preimage() -> None:
    links = _arm(channels=("links",))
    compiled = compile_scenario(_scenario(), links)
    found = compiled.evaluate(_points(2), compiled.relabel([{}, {"a": "b", "b": "a"}]))
    assert np.array_equal(found[0], compiled.evaluate(_points())[0])
    swapped = compile_scenario(_scenario(_swapped()), links).evaluate(_points())[0]
    assert np.array_equal(found[1], swapped)
    assert not np.array_equal(found[0], found[1])
    shared = compiled.evaluate(_points(), compiled.relabel([{}, {"a": "b", "b": "a"}]))
    assert np.array_equal(shared, found)


def test_an_arm_needs_a_channel_and_a_registered_link_kind() -> None:
    with pytest.raises(InvalidSpecError, match="channel"):
        compile_scenario(_scenario(), _arm(channels=()))
    kinds = tuple(k for k in _arm().registry.link_kinds if k.id != RIVAL)
    narrow = Arm(registry=Registry(link_kinds=kinds, templates={}, hops=2), channels=BOTH)
    with pytest.raises(InvalidSpecError, match="rival"):
        compile_scenario(_scenario(), narrow)


def test_a_scenario_needs_one_beta_per_known_name() -> None:
    with pytest.raises(InvalidSpecError, match="beta"):
        compile_scenario(replace(_scenario(), beta_sector=BETA[:2]), _arm())
    with pytest.raises(InvalidSpecError, match="not in the scenario"):
        compile_scenario(replace(_scenario(), names=("a", "b", "z")), _arm())


def test_points_need_every_kappa_matching_rows_and_phi_for_the_sector() -> None:
    compiled = compile_scenario(_scenario(), _arm())
    with pytest.raises(InvalidSpecError, match="no values"):
        compiled.evaluate(replace(_points(), kappas={"kappa_supplier": np.ones(1)}))
    with pytest.raises(InvalidSpecError, match="same number of rows"):
        compiled.evaluate(replace(_points(2), phi=np.ones(3)))
    with pytest.raises(InvalidSpecError, match="needs phi"):
        compiled.evaluate(_points(phi=None))
    links = compile_scenario(_scenario(), _arm(channels=("links",)))
    assert links.evaluate(_points(phi=None)).shape == (1, 3)


def test_a_relabelling_must_be_one_to_one_and_keep_the_hub() -> None:
    compiled = compile_scenario(_scenario(), _arm())
    with pytest.raises(InvalidSpecError, match="one to one"):
        compiled.relabel([{"a": "b"}])
    with pytest.raises(InvalidSpecError, match="not in the scenario"):
        compiled.relabel([{"a": "z"}])
    moved = compiled.relabel([{"h": "a", "a": "h"}])
    with pytest.raises(InvalidSpecError, match="hub"):
        compiled.evaluate(_points(), moved)
    with pytest.raises(InvalidSpecError, match="rows"):
        compiled.evaluate(_points(2), np.tile(compiled.relabel([{}]), (3, 1)))
    with pytest.raises(InvalidSpecError, match="permutation"):
        compiled.evaluate(_points(), np.zeros((1, 4), dtype=np.int64))
