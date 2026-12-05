from typing import Literal

from ripple_app.view import story
from ripple_app.view.drivers import NodeDrivers, confidence_level, node_drivers
from ripple_app.view.players import player_results
from ripple_app.view.texts import node_watch, node_why
from ripple_contracts.enums import IvSource, Stage, TimingConfidence
from ripple_contracts.models import (
    CONTRACT_VERSION,
    Baseline,
    Edge,
    MarketState,
    NodeSeries,
    ScenarioSpec,
    Snapshot,
    SpecNode,
)
from ripple_contracts.results import NodeResult, SimResult
from ripple_engine.errors import InvalidSpecError
from ripple_engine.spec.routes import link_score

PROXY_LABEL = "Usual range (volatility proxy)"
OPTIONS_LABEL = "Options range"
FEW_ANALOGUES = "few_analogues"
PRICED_IN_CONFLICT = "priced_in_conflict"


def ranks(node_ids: list[str], hub_id: str, finals: dict[str, float]) -> dict[str, int]:
    others = sorted((k for k in node_ids if k != hub_id), key=lambda k: (-abs(finals[k]), k))
    order = {hub_id: 0}
    order.update({k: r for r, k in enumerate(others, start=1)})
    return order


def baseline(state: MarketState, half_width_80: list[float]) -> Baseline:
    proxy = state.iv_source == IvSource.PROXY_EWMA_REALISED
    return Baseline(
        source=state.iv_source,
        label=PROXY_LABEL if proxy else OPTIONS_LABEL,
        implied_vol_annual=state.implied_vol_annual,
        half_width_80=half_width_80,
    )


def via_edge(spec: ScenarioSpec, node: SpecNode) -> Edge | None:
    ids = {n.entity.entity_id for n in spec.nodes}
    first: dict[str, Edge] = {}
    for edge in spec.edges:
        if edge.src_id != edge.dst_id and edge.src_id in ids and edge.dst_id in ids:
            first.setdefault(edge.edge_id, edge)
    candidates = [
        e for e in first.values() if e.src_id == node.via_id and e.dst_id == node.entity.entity_id
    ]
    return max(candidates, key=lambda e: (link_score(e), e.edge_id), default=None)


def _level(confidence: float) -> Literal[1, 2, 3]:
    level = confidence_level(confidence)
    return 3 if level == 3 else 2 if level == 2 else 1


def node_series(
    spec: ScenarioSpec, node: SpecNode, found: NodeResult, rank: tuple[int, int | None]
) -> NodeSeries:
    entity, state = node.entity, node.state
    explained: NodeDrivers = node_drivers(spec, entity.entity_id, found.contributions)
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    return NodeSeries(
        entity_id=entity.entity_id,
        name=entity.name,
        short_name=entity.short_name,
        ticker=entity.ticker,
        role=entity.role,
        hop=node.hop,
        via_id=node.via_id,
        lag_class=node.lag_class,
        onset_hours=node.onset_hours,
        timing_confidence=TimingConfidence.PRIOR,
        effect=found.effect,
        total=found.total,
        baseline=baseline(state, found.usual_range_80),
        sigma_units_final=found.sigma_units_final,
        prob_down=found.prob_down,
        confidence=explained.confidence,
        confidence_level=_level(explained.confidence),
        mcap_usd=state.mcap_usd,
        rank=rank[0],
        rank_prev=rank[1],
        drivers=explained.drivers,
        why=node_why(
            node, via_edge(spec, node), names, spec.shock.shock_class, found.effect.p50[-1]
        ),
        watch=node_watch(node, spec.shock.shock_class),
        flags=[PRICED_IN_CONFLICT] if found.priced_in_conflict else [],
    )


def matched(spec: ScenarioSpec, result: SimResult) -> list[tuple[SpecNode, NodeResult]]:
    if result.spec_hash != spec.input_hash:
        raise InvalidSpecError(f"result is for spec {result.spec_hash}, not {spec.input_hash}")
    found = {n.entity_id: n for n in result.nodes}
    wanted = [n.entity.entity_id for n in spec.nodes]
    if len(found) != len(result.nodes) or sorted(found) != sorted(wanted):
        raise InvalidSpecError("result nodes do not match the spec's nodes")
    return [(node, found[node.entity.entity_id]) for node in spec.nodes]


def all_nodes(spec: ScenarioSpec, result: SimResult, previous: Snapshot | None) -> list[NodeSeries]:
    pairs = matched(spec, result)
    finals = {found.entity_id: found.effect.p50[-1] for _, found in pairs}
    order = ranks([found.entity_id for _, found in pairs], spec.shock.target_id, finals)
    before = {} if previous is None else {n.entity_id: n.rank for n in previous.nodes}
    series = [
        node_series(spec, node, found, (order[found.entity_id], before.get(found.entity_id)))
        for node, found in pairs
    ]
    return sorted(series, key=lambda n: n.rank)


def compose(
    spec: ScenarioSpec,
    result: SimResult,
    version: int,
    previous: Snapshot | None,
) -> Snapshot:
    nodes = all_nodes(spec, result, previous)
    players, groups = player_results(spec, result.player)
    return Snapshot(
        snapshot_id=f"{spec.run_id}:v{version}",
        run_id=spec.run_id,
        version=version,
        stage=result.stage,
        preliminary=result.stage != Stage.FINAL,
        created_at=spec.created_at,
        n_runs=result.n_runs,
        seed=result.seed,
        spec_id=spec.spec_id,
        spec_hash=spec.input_hash,
        pipeline_version=spec.pipeline_version,
        engine_version=result.engine_version,
        contract_version=CONTRACT_VERSION,
        hub_id=spec.shock.target_id,
        meta=story.meta(spec, [FEW_ANALOGUES] if result.few_analogues else []),
        grid=list(spec.grid),
        nodes=nodes,
        players=players,
        scenarios=groups,
        timeline=story.timeline(spec, nodes, [(p.player, p.histogram) for p in players]),
        chapters=story.chapters(spec, nodes, players[0].player if players else None),
    )
