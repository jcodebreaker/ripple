from dataclasses import dataclass

import numpy as np

from ripple_engine.arrays import BoolArray, FloatArray, IntArray
from ripple_engine.kernels import actions, pass_through
from ripple_engine.kernels.base import Context
from ripple_engine.kernels.hub_reaction import hub_reaction, kept_share
from ripple_engine.kernels.sector import sector_moves
from ripple_engine.params.draws import Draws
from ripple_engine.params.registry import has_links
from ripple_engine.plan.model import Model


@dataclass(frozen=True)
class Primary:
    r1: FloatArray
    drift: FloatArray
    f1: FloatArray
    fd: FloatArray
    g: FloatArray
    gd: FloatArray
    demand: FloatArray


@dataclass(frozen=True)
class Outcome:
    primary: Primary
    sec: FloatArray
    weights: FloatArray
    action: IntArray
    tau: FloatArray
    shape: FloatArray


def channel_context(model: Model, draws: Draws) -> Context:
    return Context(
        layout=model.layout,
        template=model.template,
        draws=draws,
        kept=kept_share(model.template, draws),
        base=pass_through.revenue_base(draws),
    )


def primary(model: Model, given: Context, weights: FloatArray) -> Primary:
    layout, draws = model.layout, given.draws
    hub = hub_reaction(given)
    sector = sector_moves(given, hub)
    multiplier = draws.params.network.multiplier
    demand = pass_through.demand_impulse(given)
    delta = draws.params.network.delta_hop
    tilde = pass_through.free_weights(layout, weights)
    carried = weights if has_links(model.template) else np.zeros_like(weights)
    first = pass_through.from_hub(layout, carried, multiplier * hub.reaction) + demand
    first_drift = pass_through.from_hub(layout, carried, multiplier * hub.drift)
    return Primary(
        r1=hub.reaction,
        drift=hub.drift,
        f1=sector.reaction * draws.theme_gain,
        fd=sector.drift * draws.theme_gain,
        g=pass_through.propagate(tilde, first, delta, layout, model.hops),
        gd=pass_through.propagate(tilde, first_drift, delta, layout, model.hops),
        demand=demand,
    )


def is_active(shock: Primary) -> BoolArray:
    size = np.abs(shock.r1) + np.abs(shock.drift) + np.abs(shock.demand).sum(axis=1)
    return np.asarray(size > 0.0, dtype=np.bool_)


def severity(model: Model, draws: Draws) -> FloatArray:
    return np.abs(draws.z[model.template.severity])


def _action_weights(model: Model, draws: Draws, shock: Primary) -> tuple[FloatArray, IntArray]:
    config = model.player
    hold = np.zeros(draws.n, dtype=np.int64)
    if config is None:
        return actions.one_hot(hold), hold
    bucket = actions.buckets(severity(model, draws))
    active = is_active(shock)
    if draws.policy_expected:
        return actions.expected(config.policy, bucket, active), hold
    chosen = actions.choose(config.policy, bucket, draws.policy_u, active)
    return actions.one_hot(chosen), chosen


def secondary(model: Model, given: Context, weights: FloatArray, choice: FloatArray) -> FloatArray:
    config, draws, base = model.player, given.draws, given.base
    if config is None:
        return np.zeros((draws.n, model.layout.n_nodes))
    sizes = (draws.params.responses.trim_cut, draws.params.responses.counter_raise)
    trim, counter = actions.impulses(config, model.layout, base, draws.exposure, sizes)
    first = actions.first_impulse(choice, trim, counter)
    through = pass_through.masked(weights, config.propagate_edges)
    delta = draws.params.network.delta_hop
    return pass_through.propagate(through, first, delta, model.layout, model.hops)


def run(model: Model, draws: Draws) -> Outcome:
    weights = pass_through.edge_weights(model.layout, draws)
    given = channel_context(model, draws)
    shock = primary(model, given, weights)
    choice, action = _action_weights(model, draws, shock)
    return Outcome(
        primary=shock,
        sec=secondary(model, given, weights, choice),
        weights=choice,
        action=action,
        tau=np.column_stack(draws.params.timing.tau),
        shape=np.column_stack(draws.params.timing.shape),
    )
