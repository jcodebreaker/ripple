from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import EdgeType, ShockClass
from ripple_contracts.models import Driver, Slot
from ripple_engine import graph
from ripple_engine.arrays import FloatArray
from ripple_engine.ids import ANALOGUES, exposure_slot, policy_slot
from ripple_engine.model import Model
from ripple_engine.paths import decision_hours
from ripple_engine.quantiles import round_one
from ripple_engine.sampling import Draws, mean_draws
from ripple_engine.simulation import Outcome, run
from ripple_engine.theme import theme_exposure
from ripple_engine.timing import arrival, drift_ramp, player_ramp, started

THEME_LABEL = "The whole AI-chip trade moving together"
THEME_CONFIDENCE = 0.6
MAX_DRIVERS = 4


@dataclass(frozen=True)
class Term:
    slot_id: str | None
    label: str
    value: float
    confidence: float
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class NodeDrivers:
    drivers: list[Driver]
    confidence: float


@dataclass(frozen=True)
class EndFactors:
    fade: FloatArray
    ramp: FloatArray
    late: FloatArray


def end_factors(model: Model, outcome: Outcome) -> EndFactors:
    layout = model.layout
    end = layout.t_hours[-1:]
    gate = started(end, layout.onset)[:, 0]
    tau, shape = outcome.tau[:, layout.lag], outcome.shape[:, layout.lag]
    fade = arrival(end, layout.onset, tau, shape)[0, :, 0]
    late = player_ramp(end, decision_hours(model), outcome.tau[:, 2])[0, 0]
    return EndFactors(
        fade=fade,
        ramp=np.where(gate, drift_ramp(end)[0], 0.0),
        late=np.where(gate, late, 0.0),
    )


def edge_contributions(
    model: Model, draws: Draws, outcome: Outcome
) -> tuple[list[int], FloatArray]:
    layout, shock = model.layout, outcome.primary
    hub_edges = [int(e) for e in np.flatnonzero(layout.from_hub())]
    weights = graph.edge_weights(layout, draws)[0]
    base = graph.revenue_base(draws)[0]
    multiplier = float(draws.param(f"class_return_multiplier:{model.shock_class}")[0])
    spend_cut = model.shock_class == ShockClass.CUSTOMER_SPEND_CUT
    fast = np.zeros((len(hub_edges), layout.n_nodes))
    slow = np.zeros_like(fast)
    for row, e in enumerate(hub_edges):
        cut = spend_cut and layout.types[e] == EdgeType.SUPPLIER
        demand = -base[e] * float(draws.magnitude[0]) if cut else 0.0
        fast[row, layout.dst[e]] = weights[e] * multiplier * float(shock.r1[0]) + demand
        slow[row, layout.dst[e]] = weights[e] * multiplier * float(shock.drift[0])
    tilde = np.tile(graph.masked(weights[None, :], graph.hub_free(layout)), (len(hub_edges), 1))
    delta = np.full(len(hub_edges), float(draws.param("delta_hop")[0]))
    ends = end_factors(model, outcome)
    spread_fast = graph.spread(tilde, fast, delta, layout)
    spread_slow = graph.spread(tilde, slow, delta, layout)
    return hub_edges, spread_fast * ends.fade[None, :] + spread_slow * ends.ramp[None, :]


def _slot_term(slot: Slot | None, label: str, value: float, default: float) -> Term:
    if slot is None:
        return Term(None, label, value, default, ())
    return Term(slot.slot_id, label, value, slot.confidence, tuple(slot.evidence_ids))


def _edge_label(model: Model, slot: Slot | None, edge: int, node: int) -> str:
    base = slot.label if slot is not None else "Link to the shocked company"
    if int(model.layout.dst[edge]) == node:
        return base
    names = {n.entity.entity_id: n.entity.short_name for n in model.spec.nodes}
    via = names[model.layout.node_ids[int(model.layout.dst[edge])]]
    return f"Through {via}: {base[:1].lower()}{base[1:]}"


def _hub_terms(model: Model, outcome: Outcome, ends: EndFactors) -> list[Term]:
    hub, shock = model.layout.hub, outcome.primary
    value = float(shock.r1[0] * ends.fade[hub] + shock.drift[0] * ends.ramp[hub])
    slot = model.slots.get(ANALOGUES)
    label = slot.label if slot is not None else "Past comparable events"
    return [_slot_term(slot, label, value, THEME_CONFIDENCE)]


def _secondary_term(model: Model, outcome: Outcome, ends: EndFactors, node: int) -> list[Term]:
    if model.player is None:
        return []
    slot = model.slots.get(policy_slot(model.player.player.player_id))
    value = float(outcome.sec[0, node] * ends.late[node])
    label = slot.label if slot is not None else model.player.player.name
    return [_slot_term(slot, label, value, THEME_CONFIDENCE)]


def node_terms(model: Model) -> list[list[Term]]:
    draws = mean_draws(model)
    outcome = run(model, draws)
    ends = end_factors(model, outcome)
    hub_edges, contributions = edge_contributions(model, draws, outcome)
    betas = theme_exposure(model.layout.beta_theme, model.layout.hub)
    shock = outcome.primary
    out: list[list[Term]] = []
    for i in range(model.layout.n_nodes):
        if i == model.layout.hub:
            out.append(_hub_terms(model, outcome, ends) + _secondary_term(model, outcome, ends, i))
            continue
        theme = float(betas[i] * (shock.f1[0] * ends.fade[i] + shock.fd[0] * ends.ramp[i]))
        terms = [Term(None, THEME_LABEL, theme, THEME_CONFIDENCE, ())]
        for row, e in enumerate(hub_edges):
            slot = model.slots.get(exposure_slot(model.layout.edges[e].edge_id))
            label = _edge_label(model, slot, e, i)
            terms.append(_slot_term(slot, label, float(contributions[row, i]), THEME_CONFIDENCE))
        out.append(terms + _secondary_term(model, outcome, ends, i))
    return out


def summarise(terms: list[Term], fallback: float) -> NodeDrivers:
    total = sum(abs(t.value) for t in terms)
    if total <= 0.0:
        return NodeDrivers(drivers=[], confidence=fallback)
    ranked = sorted(terms, key=lambda t: (-abs(t.value), t.label))[:MAX_DRIVERS]
    ranked = [t for t in ranked if abs(t.value) > 0.0]
    shares = [abs(t.value) / total for t in ranked]
    confidence = sum(s * t.confidence for s, t in zip(shares, ranked, strict=True)) / sum(shares)
    drivers = [
        Driver(
            slot_id=t.slot_id, label=t.label, share=round_one(s), evidence_ids=list(t.evidence_ids)
        )
        for s, t in zip(shares, ranked, strict=True)
    ]
    return NodeDrivers(drivers=drivers, confidence=round_one(min(1.0, max(0.0, confidence))))


def confidence_level(confidence: float) -> int:
    if confidence >= 0.75:
        return 3
    if confidence >= 0.45:
        return 2
    return 1
