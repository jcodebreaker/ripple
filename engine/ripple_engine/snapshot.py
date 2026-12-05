from dataclasses import dataclass
from typing import Literal

from ripple_contracts.enums import Stage, TimingConfidence
from ripple_contracts.models import (
    CONTRACT_VERSION,
    Edge,
    NodeSeries,
    PlayerResult,
    Scenario,
    Snapshot,
    SpecNode,
)
from ripple_engine import dists, drivers, story
from ripple_engine.ids import ANALOGUES
from ripple_engine.model import Model
from ripple_engine.paths import PathSummary, summarise
from ripple_engine.quantiles import (
    MEDIAN,
    band,
    baseline,
    prob_down,
    quantile_series,
    rounded,
    sigma_units,
)
from ripple_engine.routes import link_score
from ripple_engine.sampling import Streams, draw, simulation_seed
from ripple_engine.scenarios import histogram, scenarios
from ripple_engine.simulation import Outcome, run
from ripple_engine.texts import node_watch, node_why
from ripple_engine.timing import FIRST_CLOSE_HOURS

PRICED_IN_LIMIT = 0.5
CONFLICT_RATIO = 2.0
FEW_ANALOGUES = "few_analogues"
PRICED_IN_CONFLICT = "priced_in_conflict"


@dataclass(frozen=True)
class SimulationResult:
    model: Model
    outcome: Outcome
    summary: PathSummary
    seed: int


def run_simulation(model: Model, stage: Stage, n_runs: int) -> SimulationResult:
    seed = simulation_seed(model.spec, stage, n_runs)
    streams = Streams(seed)
    draws = draw(model, streams, n_runs)
    outcome = run(model, draws)
    summary = summarise(model, outcome, streams, draws.param("recalibration"))
    return SimulationResult(model=model, outcome=outcome, summary=summary, seed=seed)


def ranks(node_ids: tuple[str, ...], hub: int, finals: list[float]) -> dict[str, int]:
    others = sorted(
        (i for i in range(len(node_ids)) if i != hub), key=lambda i: (-abs(finals[i]), node_ids[i])
    )
    order = {node_ids[hub]: 0}
    order.update({node_ids[i]: r for r, i in enumerate(others, start=1)})
    return order


def via_edge(model: Model, node: SpecNode) -> Edge | None:
    candidates = [
        e
        for e in model.layout.edges
        if e.src_id == node.via_id and e.dst_id == node.entity.entity_id
    ]
    return max(candidates, key=lambda e: (link_score(e), e.edge_id), default=None)


def _flags(model: Model, result: SimulationResult, index: int) -> list[str]:
    if index != model.layout.hub:
        return []
    priced = dists.mean(model.priced_in)
    first_close = story.grid_index(model.spec, FIRST_CLOSE_HOURS)
    move = abs(float(result.summary.effect[MEDIAN, index, first_close]))
    width = float(
        baseline(model.spec.nodes[index].state, model.layout.sessions).half_width_80[first_close]
    )
    return (
        [PRICED_IN_CONFLICT] if priced > PRICED_IN_LIMIT and move > CONFLICT_RATIO * width else []
    )


def _level(confidence: float) -> Literal[1, 2, 3]:
    level = drivers.confidence_level(confidence)
    return 3 if level == 3 else 2 if level == 2 else 1


def node_series(
    result: SimulationResult,
    index: int,
    rank: int,
    rank_prev: int | None,
    found: drivers.NodeDrivers,
) -> NodeSeries:
    model, summary = result.model, result.summary
    node = model.spec.nodes[index]
    entity, state = node.entity, node.state
    median = float(summary.effect[MEDIAN, index, -1])
    names = {n.entity.entity_id: n.entity.short_name for n in model.spec.nodes}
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
        effect=quantile_series(summary.effect[:, index, :]),
        total=band(summary.total[:, index, :]),
        baseline=baseline(state, model.layout.sessions),
        sigma_units_final=sigma_units(median, state.implied_vol_annual),
        prob_down=prob_down(summary.final[:, index]),
        confidence=found.confidence,
        confidence_level=_level(found.confidence),
        mcap_usd=state.mcap_usd,
        rank=rank,
        rank_prev=rank_prev,
        drivers=found.drivers,
        why=node_why(node, via_edge(model, node), names, model.shock_class, median),
        watch=node_watch(node, model.shock_class),
        flags=_flags(model, result, index),
    )


def all_nodes(result: SimulationResult, previous: Snapshot | None) -> list[NodeSeries]:
    model = result.model
    finals = rounded(result.summary.effect[MEDIAN, :, -1])
    order = ranks(model.layout.node_ids, model.layout.hub, finals)
    before = {} if previous is None else {n.entity_id: n.rank for n in previous.nodes}
    analogue = model.slots.get(ANALOGUES)
    fallback = analogue.confidence if analogue is not None else drivers.THEME_CONFIDENCE
    terms = drivers.node_terms(model)
    series = [
        node_series(result, i, order[k], before.get(k), drivers.summarise(terms[i], fallback))
        for i, k in enumerate(model.layout.node_ids)
    ]
    return sorted(series, key=lambda n: n.rank)


def player_results(result: SimulationResult) -> tuple[list[PlayerResult], list[Scenario]]:
    config = result.model.player
    if config is None:
        return [], []
    layout = result.model.layout
    shares = histogram(config.player, result.outcome.action)
    found = PlayerResult(
        player=config.player,
        policy=config.table,
        histogram=shares,
        moves=story.moves(config.player, shares),
    )
    groups = scenarios(
        config.player, result.outcome.action, result.summary.final, layout.node_ids, layout.hub
    )
    return [found], groups


def build_snapshot(
    result: SimulationResult,
    stage: Stage,
    version: int,
    previous: Snapshot | None,
    engine_version: str,
) -> Snapshot:
    model = result.model
    spec = model.spec
    nodes = all_nodes(result, previous)
    players, groups = player_results(result)
    pairs = [(p.player, p.histogram) for p in players]
    return Snapshot(
        snapshot_id=f"{spec.run_id}:v{version}",
        run_id=spec.run_id,
        version=version,
        stage=stage,
        preliminary=stage != Stage.FINAL,
        created_at=spec.created_at,
        n_runs=int(result.outcome.action.size),
        seed=result.seed,
        spec_id=spec.spec_id,
        spec_hash=spec.input_hash,
        pipeline_version=spec.pipeline_version,
        engine_version=engine_version,
        contract_version=CONTRACT_VERSION,
        hub_id=spec.shock.target_id,
        meta=story.meta(spec, [FEW_ANALOGUES] if model.reaction.few else []),
        grid=list(spec.grid),
        nodes=nodes,
        players=players,
        scenarios=groups,
        timeline=story.timeline(spec, nodes, pairs),
        chapters=story.chapters(spec, nodes, None if model.player is None else model.player.player),
    )
