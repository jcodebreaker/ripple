from datetime import UTC, datetime, time

from ripple_contracts.errors import NotFoundError
from ripple_contracts.grid import scenario_grid
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import (
    PIPELINE_VERSION,
    Edge,
    Entity,
    MarketState,
    ModelParam,
    ScenarioSpec,
    Shock,
    SpecNode,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params import dists
from ripple_engine.params.players import build_player, player_policy_slot
from ripple_engine.params.priors import overlay, prior_params, theme_vol_param
from ripple_engine.params.registry import Registry
from ripple_engine.params.resolve import calibration_means, resolve
from ripple_engine.spec.routes import MAX_HOPS, Route, find_routes, timing
from ripple_engine.spec.slots import edge_slots, shock_slots


def market_states(kb: KnowledgeBase, entity_ids: list[str]) -> dict[str, MarketState]:
    try:
        return {s.entity_id: s for s in kb.market_state(entity_ids)}
    except NotFoundError:
        found: dict[str, MarketState] = {}
        for entity_id in entity_ids:
            try:
                found.update({s.entity_id: s for s in kb.market_state([entity_id])})
            except NotFoundError:
                continue
        return found


def build_params(kb: KnowledgeBase) -> list[ModelParam]:
    known = kb.model_params()
    merged = overlay(prior_params(), known)
    kept = [p for p in merged if p.name != "theme_vol_daily"]
    return sorted([*kept, theme_vol_param(kb.theme_vol_daily(), known)], key=lambda p: p.name)


def _nodes(
    entities: dict[str, Entity], states: dict[str, MarketState], routes: dict[str, Route]
) -> list[SpecNode]:
    nodes = []
    for entity_id in sorted(routes, key=lambda k: (routes[k].hop, k)):
        route = routes[entity_id]
        lag, onset = timing(entities[entity_id], route)
        nodes.append(
            SpecNode(
                entity=entities[entity_id],
                state=states[entity_id],
                hop=route.hop,
                via_id=None if route.via is None else route.via.src_id,
                lag_class=lag,
                onset_hours=onset,
            )
        )
    return nodes


def _graph(
    shock: Shock, kb: KnowledgeBase
) -> tuple[dict[str, Entity], dict[str, MarketState], dict[str, Route], list[Edge]]:
    sub = kb.neighbourhood(shock.target_id, hops=MAX_HOPS)
    entities = {e.entity_id: e for e in sub.entities}
    states = market_states(kb, sorted(entities))
    if shock.target_id not in states:
        raise NotFoundError(f"no market state for the shocked company {shock.target_id}")
    candidates = kb.edges_between(sorted(states))
    routes = find_routes(shock.target_id, candidates, set(states))
    edges = [e for e in candidates if e.src_id in routes and e.dst_id in routes]
    return entities, states, routes, sorted(edges, key=lambda e: e.edge_id)


def build_spec(shock: Shock, kb: KnowledgeBase, run_id: str, registry: Registry) -> ScenarioSpec:
    rules, words = registry.for_shock(shock.shock_class), registry.words()
    template = rules.template
    entities, states, routes, edges = _graph(shock, kb)
    nodes = _nodes(entities, states, routes)
    params = build_params(kb)
    resolved = resolve(params, shock, rules)
    events = kb.events(shock.shock_class)
    names = {k: entities[k].short_name for k in routes}
    kinds = rules.link_kinds
    slots = [s for edge in edges for s in edge_slots(edge, names, shock.as_of, kinds, words)]
    m_ref = dists.mean(resolved.kernels.reaction.m_ref.dist)
    slots.extend(shock_slots(shock, events, m_ref, template, words))
    wording = words.templates[template.id].player
    player = build_player(shock, [n.entity for n in nodes], edges, template.player, wording)
    if player is not None and template.player is not None:
        lambda_policy = calibration_means(resolved).lambda_policy
        slots.append(player_policy_slot(player, template.player, words, lambda_policy))
    spec = ScenarioSpec(
        spec_id=f"{run_id}:s1",
        spec_version=1,
        run_id=run_id,
        shock=shock,
        nodes=nodes,
        edges=edges,
        slots=slots,
        params=params,
        events=events,
        players=[] if player is None else [player],
        grid=scenario_grid(),
        registry=rules,
        pipeline_version=PIPELINE_VERSION,
        created_at=datetime.combine(shock.as_of, time(), tzinfo=UTC),
        input_hash="",
    )
    return with_hash(spec)


def with_hash(spec: ScenarioSpec) -> ScenarioSpec:
    return spec.model_copy(update={"input_hash": spec_input_hash(spec)})


def verify_hash(spec: ScenarioSpec) -> ScenarioSpec:
    if spec_input_hash(spec) != spec.input_hash:
        raise InvalidSpecError(f"spec {spec.spec_id} does not match its input hash")
    return spec
