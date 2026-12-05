import math
from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import ShockClass
from ripple_engine import actions, graph
from ripple_engine.arrays import BoolArray, FloatArray, IntArray
from ripple_engine.base_reaction import hub_reaction, magnitude_scale
from ripple_engine.model import Model
from ripple_engine.sampling import Draws
from ripple_engine.theme import theme_moves
from ripple_engine.units import PERCENT, TRADING_DAYS

TAU_NAMES = ("tau_immediate_h", "tau_next_session_h", "tau_drift_h")
SHAPE_NAMES = ("k_immediate", "k_next_session", "k_drift")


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


def hub_moves(model: Model, draws: Draws) -> tuple[FloatArray, FloatArray, FloatArray]:
    sigma = float(model.layout.implied_vol[model.layout.hub]) / math.sqrt(TRADING_DAYS) * PERCENT
    scale = magnitude_scale(model.shock_class, draws.magnitude, draws.param("m_ref"))
    kept = (1.0 - draws.priced_in) * scale
    r1, drift = hub_reaction(draws.z["firm1"], draws.z["firm20"], sigma, kept)
    return r1, drift, kept


def primary(model: Model, draws: Draws, weights: FloatArray, base: FloatArray) -> Primary:
    layout = model.layout
    r1, drift, kept = hub_moves(model, draws)
    f1, fd = theme_moves(model.shock_class, model.phi_name, draws, (r1, drift), kept)
    multiplier = draws.param(f"class_return_multiplier:{model.shock_class}")
    shock_class = model.shock_class
    demand = (
        graph.demand(layout, base, draws.magnitude)
        if shock_class == ShockClass.CUSTOMER_SPEND_CUT
        else np.zeros((draws.n, layout.n_nodes))
    )
    tilde = graph.masked(weights, graph.hub_free(layout))
    delta = draws.param("delta_hop")
    first = graph.from_hub(layout, weights, multiplier * r1) + demand
    first_drift = graph.from_hub(layout, weights, multiplier * drift)
    return Primary(
        r1=r1,
        drift=drift,
        f1=f1,
        fd=fd,
        g=graph.spread(tilde, first, delta, layout),
        gd=graph.spread(tilde, first_drift, delta, layout),
        demand=demand,
    )


def is_active(shock: Primary) -> BoolArray:
    size = np.abs(shock.r1) + np.abs(shock.drift) + np.abs(shock.demand).sum(axis=1)
    return np.asarray(size > 0.0, dtype=np.bool_)


def severity(model: Model, draws: Draws) -> FloatArray:
    key = "firm1" if model.shock_class == ShockClass.KEY_PERSON_DEPARTURE else "theme1"
    return np.abs(draws.z[key])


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


def secondary(
    model: Model, draws: Draws, weights: FloatArray, base: FloatArray, choice: FloatArray
) -> FloatArray:
    config = model.player
    if config is None:
        return np.zeros((draws.n, model.layout.n_nodes))
    sizes = (draws.param("action_trim_cut"), draws.param("action_counter_raise"))
    trim, counter = actions.impulses(config, model.layout, base, draws.exposure, sizes)
    first = actions.first_impulse(choice, trim, counter)
    through = graph.masked(weights, config.propagate_edges)
    return graph.spread(through, first, draws.param("delta_hop"), model.layout)


def run(model: Model, draws: Draws) -> Outcome:
    weights = graph.edge_weights(model.layout, draws)
    base = graph.revenue_base(draws)
    shock = primary(model, draws, weights, base)
    choice, action = _action_weights(model, draws, shock)
    return Outcome(
        primary=shock,
        sec=secondary(model, draws, weights, base, choice),
        weights=choice,
        action=action,
        tau=np.column_stack([draws.param(n) for n in TAU_NAMES]),
        shape=np.column_stack([draws.param(n) for n in SHAPE_NAMES]),
    )
