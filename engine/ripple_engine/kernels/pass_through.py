from collections.abc import Mapping

import numpy as np

from ripple_engine.arrays import BoolArray, FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.base import Context
from ripple_engine.kernels.layout import Layout, Links
from ripple_engine.params.draws import Draws
from ripple_engine.params.registry import demand_kinds
from ripple_engine.units import PERCENT


def kind_matrix(links: Links, values: Mapping[str, FloatArray], n: int) -> FloatArray:
    kappa = np.zeros((n, len(links.edges)))
    for kind, value in values.items():
        kappa[:, links.of_kinds(kind)] = value[:, None]
    return kappa


def kappa_matrix(layout: Layout, draws: Draws) -> FloatArray:
    return kind_matrix(layout, draws.params.network.kappas, draws.n)


def link_weights(
    sign: FloatArray,
    kappa: FloatArray,
    exposure: FloatArray,
    alpha: FloatArray | float,
    exists: FloatArray,
) -> FloatArray:
    strength = np.power(exposure, alpha)
    return sign * kappa * strength * exists


def edge_weights(layout: Layout, draws: Draws) -> FloatArray:
    alpha = draws.params.network.alpha[:, None]
    kappa = kappa_matrix(layout, draws)
    weights = link_weights(draws.sign, kappa, draws.exposure, alpha, draws.exists)
    return weights * draws.reach * draws.gain


def revenue_base(draws: Draws) -> FloatArray:
    network = draws.params.network
    return network.kappa_rev[:, None] * draws.exposure * draws.exists * draws.reach * PERCENT


def masked(values: FloatArray, mask: BoolArray) -> FloatArray:
    return np.where(mask[None, :], values, 0.0)


def push(weights: FloatArray, values: FloatArray, layout: Links) -> FloatArray:
    return (weights * values[:, layout.src]) @ layout.scatter


def hub_free(layout: Links) -> BoolArray:
    hub = np.zeros(layout.n_nodes, dtype=np.bool_)
    hub[layout.hub] = True
    return layout.avoiding(hub)


def from_hub(layout: Links, weights: FloatArray, impulse: FloatArray) -> FloatArray:
    return masked(weights * impulse[:, None], layout.from_hub()) @ layout.scatter


def demand_impulse(context: Context) -> FloatArray:
    layout, draws = context.layout, context.draws
    mask = layout.from_hub() & layout.of_kinds(*demand_kinds(context.template))
    return masked(-context.base * draws.magnitude[:, None], mask) @ layout.scatter


def propagate(
    weights: FloatArray, first: FloatArray, delta: FloatArray, layout: Links, hops: int
) -> FloatArray:
    if hops < 1:
        raise InvalidSpecError(f"propagation needs at least one hop, not {hops}")
    step = delta[:, None]
    decay = np.ones_like(step)
    current, total = first, first
    for _ in range(hops - 1):
        current = push(weights, current, layout)
        decay = decay * step
        total = total + decay * current
    return total


def free_weights(layout: Links, weights: FloatArray) -> FloatArray:
    return masked(weights, hub_free(layout))
