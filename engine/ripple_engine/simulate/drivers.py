from dataclasses import dataclass

import numpy as np

from ripple_contracts.results import AnalogueTerm, Contribution, LinkTerm, PlayerTerm, ThemeTerm
from ripple_engine.arrays import FloatArray
from ripple_engine.kernels import pass_through
from ripple_engine.kernels.sector import sector_exposure
from ripple_engine.kernels.timing import arrival, drift_ramp, player_ramp, started
from ripple_engine.params.draws import Draws
from ripple_engine.params.registry import demand_kinds, has_links
from ripple_engine.plan.model import Model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.paths import decision_hours
from ripple_engine.simulate.run import Outcome, run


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
    weights = pass_through.edge_weights(layout, draws)[0]
    base = pass_through.revenue_base(draws)[0]
    multiplier = float(draws.params.network.multiplier[0])
    targets = demand_kinds(model.template)
    carried = 1.0 if has_links(model.template) else 0.0
    fast = np.zeros((len(hub_edges), layout.n_nodes))
    slow = np.zeros_like(fast)
    for row, e in enumerate(hub_edges):
        cut = layout.types[e] in targets
        demand = -base[e] * float(draws.magnitude[0]) if cut else 0.0
        fast[row, layout.dst[e]] = carried * weights[e] * multiplier * float(shock.r1[0]) + demand
        slow[row, layout.dst[e]] = carried * weights[e] * multiplier * float(shock.drift[0])
    tilde = np.tile(pass_through.free_weights(layout, weights[None, :]), (len(hub_edges), 1))
    delta = np.full(len(hub_edges), float(draws.params.network.delta_hop[0]))
    ends = end_factors(model, outcome)
    spread_fast = pass_through.propagate(tilde, fast, delta, layout, model.hops)
    spread_slow = pass_through.propagate(tilde, slow, delta, layout, model.hops)
    return hub_edges, spread_fast * ends.fade[None, :] + spread_slow * ends.ramp[None, :]


def _hub_terms(model: Model, outcome: Outcome, ends: EndFactors) -> list[Contribution]:
    hub, shock = model.layout.hub, outcome.primary
    value = float(shock.r1[0] * ends.fade[hub] + shock.drift[0] * ends.ramp[hub])
    return [AnalogueTerm(source="analogues", value=value)]


def _secondary_term(
    model: Model, outcome: Outcome, ends: EndFactors, node: int
) -> list[Contribution]:
    if model.player is None:
        return []
    return [PlayerTerm(source="player", value=float(outcome.sec[0, node] * ends.late[node]))]


def _link_term(model: Model, edge: int, value: float) -> LinkTerm:
    layout = model.layout
    via = layout.node_ids[int(layout.dst[edge])]
    return LinkTerm(source="link", value=value, edge=layout.edges[edge].ref, via_id=via)


def node_terms(model: Model) -> list[list[Contribution]]:
    draws = mean_draws(model)
    outcome = run(model, draws)
    ends = end_factors(model, outcome)
    hub_edges, contributions = edge_contributions(model, draws, outcome)
    betas = sector_exposure(model.layout.beta_theme, model.layout.hub)
    shock = outcome.primary
    out: list[list[Contribution]] = []
    for i in range(model.layout.n_nodes):
        if i == model.layout.hub:
            out.append(_hub_terms(model, outcome, ends) + _secondary_term(model, outcome, ends, i))
            continue
        theme = float(betas[i] * (shock.f1[0] * ends.fade[i] + shock.fd[0] * ends.ramp[i]))
        terms: list[Contribution] = [ThemeTerm(source="theme", value=theme)]
        terms += [
            _link_term(model, e, float(contributions[row, i])) for row, e in enumerate(hub_edges)
        ]
        out.append(terms + _secondary_term(model, outcome, ends, i))
    return out
