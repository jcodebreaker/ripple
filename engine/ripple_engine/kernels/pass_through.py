import numpy as np

from ripple_engine.arrays import BoolArray, FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.base import Context
from ripple_engine.kernels.layout import Layout
from ripple_engine.params.draws import Draws
from ripple_engine.units import PERCENT


def kappa_matrix(layout: Layout, draws: Draws) -> FloatArray:
    kappa = np.zeros((draws.n, len(layout.edges)))
    for kind, value in draws.params.network.kappas.items():
        kappa[:, layout.of_kinds(kind)] = value[:, None]
    return kappa


def edge_weights(layout: Layout, draws: Draws) -> FloatArray:
    alpha = draws.params.network.alpha[:, None]
    strength = np.power(draws.exposure, alpha)
    return draws.sign * kappa_matrix(layout, draws) * strength * draws.exists


def revenue_base(draws: Draws) -> FloatArray:
    return draws.params.network.kappa_rev[:, None] * draws.exposure * draws.exists * PERCENT


def masked(values: FloatArray, mask: BoolArray) -> FloatArray:
    return np.where(mask[None, :], values, 0.0)


def push(weights: FloatArray, values: FloatArray, layout: Layout) -> FloatArray:
    return (weights * values[:, layout.src]) @ layout.scatter


def hub_free(layout: Layout) -> BoolArray:
    hub = np.zeros(layout.n_nodes, dtype=np.bool_)
    hub[layout.hub] = True
    return layout.avoiding(hub)


def from_hub(layout: Layout, weights: FloatArray, impulse: FloatArray) -> FloatArray:
    return masked(weights * impulse[:, None], layout.from_hub()) @ layout.scatter


def demand_impulse(context: Context) -> FloatArray:
    layout, draws = context.layout, context.draws
    mask = layout.from_hub() & layout.of_kinds(*context.template.demand_through)
    return masked(-context.base * draws.magnitude[:, None], mask) @ layout.scatter


def propagate(
    weights: FloatArray, first: FloatArray, delta: FloatArray, layout: Layout, hops: int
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
