from dataclasses import dataclass, replace
from datetime import UTC, date, datetime

import numpy as np

from ripple_contracts.dists import Beta, BetaParams, Dist, Point, PointParams
from ripple_contracts.enums import (
    Calendar,
    DistKind,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    IvSource,
    LagClass,
    RoleClass,
    ShockClass,
    SourceTier,
)
from ripple_contracts.models import Edge, Entity, MarketState, ScenarioSpec, Slot
from ripple_contracts.refs import EdgeSlot, SlotRef, parse_slot_ref
from ripple_engine.arrays import FloatArray
from ripple_engine.params.draws import Streams
from ripple_engine.params.registry import SHIPPED_REGISTRY
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import draw
from ripple_engine.sensitivity.coverage import shock_fixed
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.run import Outcome, run
from ripple_engine.spec.build import build_spec, with_hash
from ripple_testing import InMemoryKB, make_shock
from ripple_testing.mini_kb import MiniKBData, load_mini_kb

RUN_ID = "run_000000000001"
KAPPAS = tuple(kind.kappa for kind in SHIPPED_REGISTRY.link_kinds)

type Link = tuple[str, str, EdgeType, float, float, float]
ROLES = tuple(RoleClass)
EXPOSURE_KINDS = {
    EdgeType.SUPPLIER: ExposureKind.REV_SHARE,
    EdgeType.CUSTOMER: ExposureKind.COGS_SHARE,
    EdgeType.RIVAL: ExposureKind.OVERLAP_SCORE,
}
CALENDARS = (Calendar.US, Calendar.US, Calendar.TW, Calendar.KR, Calendar.JP)


def entity(entity_id: str, role: RoleClass, calendar: Calendar, hub: bool) -> Entity:
    return Entity(
        entity_id=entity_id,
        name=f"Company {entity_id.upper()}",
        short_name=entity_id.upper(),
        ticker=entity_id.upper(),
        yf_symbol=entity_id.upper(),
        country="US",
        calendar=calendar,
        currency="USD",
        role="Synthetic company",
        role_class=role,
        is_hub=hub,
    )


def state(entity_id: str, beta_theme: float, vol: float) -> MarketState:
    return MarketState(
        entity_id=entity_id,
        as_of=date(2026, 12, 3),
        last_close=100.0,
        mcap_usd=1e11,
        vol_ewma_annual=vol,
        idio_vol_daily=vol / 20.0,
        beta_market=1.0,
        beta_theme=beta_theme,
        implied_vol_annual=vol,
        iv_source=IvSource.PROXY_EWMA_REALISED,
        price_source="synthetic",
    )


def edge(src: str, dst: str, kind: EdgeType, exposure: float, basis: ExposureBasis) -> Edge:
    return Edge(
        edge_id=f"{src}>{dst}:{kind}",
        src_id=src,
        dst_id=dst,
        type=kind,
        exposure_kind=EXPOSURE_KINDS[kind],
        exposure_basis=basis,
        exposure_mean=exposure,
        exposure_n_eff=30.0,
        p_exists=0.95,
        sign_prior=0.95 if kind != EdgeType.RIVAL else 0.4,
        lag_class=LagClass.IMMEDIATE,
        period="FY2025",
        confidence=0.8,
        tier=SourceTier.FILING,
        inferred=False,
        valid_from=date(2025, 1, 1),
        recorded_at=datetime(2026, 1, 1, tzinfo=UTC),
        pipeline_version="p1.0.0",
    )


def replace_graph(
    entities: list[Entity], states: list[MarketState], edges: list[Edge], hub_id: str = "nvda"
) -> MiniKBData:
    base = load_mini_kb()
    hub = next(e for e in base.entities if e.entity_id == hub_id)
    hub_state = next(s for s in base.market_states if s.entity_id == hub_id)
    return base.model_copy(
        update={
            "entities": [hub, *entities],
            "market_states": [hub_state, *states],
            "edges": edges,
        }
    )


def wide_kb(n_nodes: int, seed: int, first_hop: int = 15) -> InMemoryKB:
    rng = np.random.default_rng(seed)
    ids = [f"c{i:02d}" for i in range(1, n_nodes)]
    entities = [
        entity(k, ROLES[i % len(ROLES)], CALENDARS[i % len(CALENDARS)], False)
        for i, k in enumerate(ids)
    ]
    states = [state(k, float(rng.uniform(0.4, 1.5)), float(rng.uniform(0.25, 0.8))) for k in ids]
    first, rest = ids[:first_hop], ids[first_hop:]
    kinds = (EdgeType.SUPPLIER, EdgeType.SUPPLIER, EdgeType.CUSTOMER, EdgeType.RIVAL)
    edges = [
        edge("nvda", k, kinds[i % 4], float(rng.uniform(0.02, 0.4)), ExposureBasis.DISCLOSED)
        for i, k in enumerate(first)
    ]
    pairs = {(str(rng.choice(first)), k) for k in rest}
    while len(pairs) < 150 - len(edges):
        a, b = rng.choice(ids, size=2, replace=False)
        pairs.add((str(a), str(b)))
    edges += [
        edge(a, b, kinds[i % 4], float(rng.uniform(0.02, 0.4)), ExposureBasis.CLASS_PRIOR)
        for i, (a, b) in enumerate(sorted(pairs))
    ]
    return InMemoryKB(replace_graph(entities, states, edges))


def chain_kb(exposures: tuple[float, float], hub_id: str) -> InMemoryKB:
    entities = [
        entity("a", RoleClass.FOUNDRY, Calendar.US, False),
        entity("b", RoleClass.EQUIPMENT, Calendar.US, False),
    ]
    states = [state("a", 1.0, 0.4), state("b", 1.0, 0.4)]
    edges = [
        edge(hub_id, "a", EdgeType.SUPPLIER, exposures[0], ExposureBasis.DISCLOSED),
        edge("a", "b", EdgeType.SUPPLIER, exposures[1], ExposureBasis.DISCLOSED),
    ]
    return InMemoryKB(replace_graph(entities, states, edges, hub_id))


def graph_kb(hub_id: str, roles: list[RoleClass], links: list[Link]) -> InMemoryKB:
    ids = [f"g{i}" for i in range(len(roles))]
    entities = [
        entity(k, role, CALENDARS[i % len(CALENDARS)], False)
        for i, (k, role) in enumerate(zip(ids, roles, strict=True))
    ]
    states = [state(k, 0.5 + 0.1 * i, 0.3 + 0.05 * i) for i, k in enumerate(ids)]
    edges = [
        edge(src, dst, kind, exposure, ExposureBasis.DISCLOSED).model_copy(
            update={"exposure_n_eff": n_eff, "p_exists": p_exists}
        )
        for src, dst, kind, exposure, n_eff, p_exists in links
    ]
    return InMemoryKB(replace_graph(entities, states, edges, hub_id))


def set_slot(spec: ScenarioSpec, ref: SlotRef, dist: Dist | None, **extra: object) -> ScenarioSpec:
    changes = {**extra} if dist is None else {"dist": dist, **extra}
    slot_id = str(ref)

    def update(slot: Slot) -> Slot:
        return slot.model_copy(update=changes) if slot.slot_id == slot_id else slot

    return with_hash(spec.model_copy(update={"slots": [update(s) for s in spec.slots]}))


def beta(mean: float, n_eff: float) -> Dist:
    return Beta(kind=DistKind.BETA, params=BetaParams(mean=mean, n_eff=n_eff))


def point(value: float) -> Dist:
    return Point(kind=DistKind.POINT, params=PointParams(value=value))


def fresh_spec(shock_class: ShockClass, kb: InMemoryKB | None = None) -> ScenarioSpec:
    return build_spec(make_shock(shock_class), kb or InMemoryKB(), RUN_ID, SHIPPED_REGISTRY)


@dataclass(frozen=True)
class Simulated:
    model: Model
    outcome: Outcome
    final: FloatArray


def simulate_raw(spec: ScenarioSpec, n_runs: int, seed: int) -> Simulated:
    model = compile_model(spec)
    outcome = run(model, draw(model, Streams(seed), n_runs))
    return Simulated(model=model, outcome=outcome, final=final_effect(model, outcome))


def few_events(spec: ScenarioSpec, count: int) -> ScenarioSpec:
    return with_hash(spec.model_copy(update={"events": spec.events[:count]}))


def edge_component(
    spec: ScenarioSpec, edge_id: str, entity_id: str, n_runs: int, seed: int
) -> FloatArray:
    model = compile_model(spec)
    draws = shock_fixed(model, draw(model, Streams(seed), n_runs))
    column = [e.edge_id for e in model.layout.edges].index(edge_id)
    exists = draws.exists.copy()
    exists[:, column] = 0.0
    node = model.layout.index(entity_id)
    full = final_effect(model, run(model, draws))[:, node]
    without = final_effect(model, run(model, replace(draws, exists=exists)))[:, node]
    return np.asarray(full - without, dtype=np.float64)


def relative_spread(values: FloatArray) -> float | None:
    size = float(np.mean(np.abs(values)))
    if size <= 1e-12:
        return None
    return float(np.sqrt(np.mean(np.square(values)))) / size


def column(spec: ScenarioSpec, entity_id: str) -> int:
    return [n.entity.entity_id for n in spec.nodes].index(entity_id)


def ordered(rows: list[list[float]]) -> bool:
    stacked = np.array(rows)
    return bool(np.all(np.diff(stacked, axis=0) >= 0.0))


def without_rivals(spec: ScenarioSpec, kappa: float) -> ScenarioSpec:
    edges = [e for e in spec.edges if e.type != EdgeType.RIVAL]
    kept = {e.edge_id for e in edges}
    refs = {s.slot_id: parse_slot_ref(s.slot_id) for s in spec.slots}
    slots = [
        s
        for s in spec.slots
        if not isinstance(ref := refs[s.slot_id], EdgeSlot) or str(ref.edge) in kept
    ]
    fixed = point(kappa)
    params = [p.model_copy(update={"dist": fixed}) if p.name in KAPPAS else p for p in spec.params]
    return with_hash(spec.model_copy(update={"edges": edges, "slots": slots, "params": params}))
