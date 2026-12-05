import math
from datetime import UTC, date, datetime, time

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Beta,
    BetaParams,
    Dist,
    LogNormal,
    LogNormalParams,
    Normal,
    NormalParams,
    Point,
    PointParams,
)
from ripple_contracts.enums import (
    Calendar,
    DistKind,
    EdgeType,
    ExposureBasis,
    LagClass,
    ParamSource,
    ShockClass,
    SlotKind,
    SlotStatus,
)
from ripple_contracts.grid import scenario_grid
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import (
    PIPELINE_VERSION,
    AnalogueSet,
    Edge,
    Entity,
    MarketState,
    ModelParam,
    ScenarioSpec,
    Shock,
    Slot,
    SpecNode,
    Subgraph,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import ANALOGUES, MAGNITUDE, PRICED_IN, EdgeField, EdgeSlot
from ripple_testing.fake_players import build_player, policy_slot

FAST_ONSET = {Calendar.US: 0.05, Calendar.JP: 2.5, Calendar.KR: 2.5, Calendar.TW: 3.5}
DRIFT_ONSET = {Calendar.US: 17.0, Calendar.JP: 26.5, Calendar.KR: 26.5, Calendar.TW: 27.5}
PRIOR_PARAMS = (
    ("exposure_alpha", Point(kind=DistKind.POINT, params=PointParams(value=0.5))),
    ("delta_hop", Normal(kind=DistKind.NORMAL, params=NormalParams(mu=0.5, sigma=0.1))),
    (
        "kappa_rev",
        LogNormal(kind=DistKind.LOGNORMAL, params=LogNormalParams(median=1.5, sigma=0.5)),
    ),
)
EXPOSURE_LABELS = {
    EdgeType.SUPPLIER: "Share of {dst} sales from {src}",
    EdgeType.CUSTOMER: "Share of {dst} purchases from {src}",
    EdgeType.RIVAL: "Product overlap of {dst} with {src}",
}


def via_edges(sub: Subgraph) -> dict[str, Edge]:
    chosen: dict[str, Edge] = {}
    for edge in sorted(sub.edges, key=lambda e: e.edge_id):
        if sub.hops[edge.src_id] + 1 != sub.hops[edge.dst_id]:
            continue
        current = chosen.get(edge.dst_id)
        if current is None or _via_weight(edge) > _via_weight(current):
            chosen[edge.dst_id] = edge
    return chosen


def _via_weight(edge: Edge) -> float:
    return edge.p_exists * math.sqrt(edge.exposure_mean)


def _timing(entity: Entity, hop: int, via: Edge | None) -> tuple[LagClass, float]:
    if via is None:
        return LagClass.IMMEDIATE, 0.0
    if hop == 1 and via.exposure_basis != ExposureBasis.CLASS_PRIOR:
        lag = LagClass.IMMEDIATE if entity.calendar == Calendar.US else LagClass.NEXT_SESSION
        return lag, FAST_ONSET[entity.calendar]
    return LagClass.DRIFT, DRIFT_ONSET[entity.calendar]


def _nodes(sub: Subgraph, states: list[MarketState]) -> list[SpecNode]:
    by_id = {s.entity_id: s for s in states}
    vias = via_edges(sub)
    nodes = []
    for entity in sorted(sub.entities, key=lambda e: (sub.hops[e.entity_id], e.entity_id)):
        via = vias.get(entity.entity_id)
        lag, onset = _timing(entity, sub.hops[entity.entity_id], via)
        nodes.append(
            SpecNode(
                entity=entity,
                state=by_id[entity.entity_id],
                hop=sub.hops[entity.entity_id],
                via_id=None if via is None else via.src_id,
                lag_class=lag,
                onset_hours=onset,
            )
        )
    return nodes


def _edge_slot(edge: Edge, kind: SlotKind, label: str, dist: Dist, as_of: date) -> Slot:
    suffixes: dict[SlotKind, EdgeField] = {
        SlotKind.EDGE_EXPOSURE: "exposure",
        SlotKind.EDGE_EXISTS: "exists",
        SlotKind.EDGE_SIGN: "sign",
    }
    suffix = suffixes[kind]
    return Slot(
        slot_id=str(EdgeSlot(edge.ref, suffix)),
        kind=kind,
        subject_id=edge.dst_id,
        label=label,
        dist=dist,
        confidence=edge.confidence,
        n_eff=edge.exposure_n_eff,
        status=SlotStatus.KB,
        evidence_ids=list(edge.evidence_ids),
        age_days=max(0, (as_of - edge.recorded_at.date()).days),
    )


def _edge_slots(edge: Edge, names: dict[str, str], as_of: date) -> list[Slot]:
    src, dst = names[edge.src_id], names[edge.dst_id]
    exposure = Beta(
        kind=DistKind.BETA, params=BetaParams(mean=edge.exposure_mean, n_eff=edge.exposure_n_eff)
    )
    exists = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.p_exists))
    label = EXPOSURE_LABELS[edge.type].format(src=src, dst=dst)
    slots = [
        _edge_slot(edge, SlotKind.EDGE_EXPOSURE, label, exposure, as_of),
        _edge_slot(
            edge, SlotKind.EDGE_EXISTS, f"Whether {src} and {dst} are linked", exists, as_of
        ),
    ]
    if edge.type == EdgeType.RIVAL:
        sign = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=edge.sign_prior))
        slots.append(
            _edge_slot(edge, SlotKind.EDGE_SIGN, f"Whether {dst} moves with {src}", sign, as_of)
        )
    return slots


def _shock_slots(shock: Shock, n_events: int) -> list[Slot]:
    slots = [
        Slot(
            slot_id=str(PRICED_IN),
            kind=SlotKind.PRICED_IN,
            subject_id=shock.target_id,
            label="How much the market already expects",
            dist=Beta(
                kind=DistKind.BETA, params=BetaParams(mean=shock.priced_in_prior, n_eff=10.0)
            ),
            confidence=0.3,
            n_eff=10.0,
            status=SlotStatus.KB,
        ),
        Slot(
            slot_id=str(ANALOGUES),
            kind=SlotKind.ANALOGUE_SET,
            subject_id=shock.target_id,
            label="Past comparable events",
            confidence=min(1.0, n_events / 30),
            n_eff=float(n_events),
            status=SlotStatus.KB,
        ),
    ]
    if shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT and shock.magnitude is not None:
        slots.append(
            Slot(
                slot_id=str(MAGNITUDE),
                kind=SlotKind.SHOCK_MAGNITUDE,
                subject_id=shock.target_id,
                label="Size of the spending cut",
                dist=Point(kind=DistKind.POINT, params=PointParams(value=shock.magnitude)),
                confidence=1.0,
                n_eff=1.0,
                status=SlotStatus.KB,
            )
        )
    return slots


def _params(kb: KnowledgeBase) -> list[ModelParam]:
    merged = {
        name: ModelParam(
            name=name,
            dist=dist,
            source=ParamSource.PRIOR,
            note="Fake engine prior.",
            pipeline_version=PIPELINE_VERSION,
        )
        for name, dist in PRIOR_PARAMS
    }
    merged.update({p.name: p for p in kb.model_params()})
    return [merged[k] for k in sorted(merged)]


def build_fake_spec(shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec:
    sub = kb.neighbourhood(shock.target_id, hops=2)
    ids = sorted(sub.hops)
    edges = kb.edges_between(ids)
    events = kb.events(shock.shock_class)
    names = {e.entity_id: e.short_name for e in sub.entities}
    slots = [s for edge in edges for s in _edge_slots(edge, names, shock.as_of)]
    slots.extend(_shock_slots(shock, len(events)))
    player = build_player(shock, sorted(sub.entities, key=lambda e: e.entity_id), edges)
    if player is not None:
        slots.append(policy_slot(player))
    analogues = AnalogueSet(event_ids=[e.event_id for e in events])
    slots = [
        s.model_copy(update={"analogues": analogues}) if s.kind == SlotKind.ANALOGUE_SET else s
        for s in slots
    ]
    spec = ScenarioSpec(
        spec_id=f"{run_id}:s1",
        spec_version=1,
        run_id=run_id,
        shock=shock,
        nodes=_nodes(sub, kb.market_state(ids)),
        edges=edges,
        slots=slots,
        params=_params(kb),
        events=events,
        players=[] if player is None else [player],
        grid=scenario_grid(),
        pipeline_version=PIPELINE_VERSION,
        created_at=datetime.combine(shock.as_of, time(), tzinfo=UTC),
        input_hash="",
    )
    return spec.model_copy(update={"input_hash": spec_input_hash(spec)})
