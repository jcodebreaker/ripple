import numpy as np

from ripple_contracts.enums import EdgeType
from ripple_engine.arrays import BoolArray, FloatArray
from ripple_engine.layout import Layout
from ripple_engine.sampling import Draws
from ripple_engine.units import PERCENT

KAPPA_NAMES = {
    EdgeType.SUPPLIER: "kappa_supplier",
    EdgeType.CUSTOMER: "kappa_customer",
    EdgeType.RIVAL: "kappa_rival",
}


def kappa_matrix(layout: Layout, draws: Draws) -> FloatArray:
    kappa = np.zeros((draws.n, len(layout.edges)))
    for edge_type, name in KAPPA_NAMES.items():
        mask = layout.of_type(edge_type)
        kappa[:, mask] = draws.param(name)[:, None]
    return kappa


def edge_weights(layout: Layout, draws: Draws) -> FloatArray:
    alpha = draws.param("exposure_alpha")[:, None]
    strength = np.power(draws.exposure, alpha)
    return draws.sign * kappa_matrix(layout, draws) * strength * draws.exists


def revenue_base(draws: Draws) -> FloatArray:
    return draws.param("kappa_rev")[:, None] * draws.exposure * draws.exists * PERCENT


def masked(values: FloatArray, mask: BoolArray) -> FloatArray:
    return np.where(mask[None, :], values, 0.0)


def push(weights: FloatArray, values: FloatArray, layout: Layout) -> FloatArray:
    return (weights * values[:, layout.src]) @ layout.scatter


def spread(weights: FloatArray, first: FloatArray, delta: FloatArray, layout: Layout) -> FloatArray:
    second = push(weights, first, layout)
    third = push(weights, second, layout)
    decay = delta[:, None]
    return first + decay * second + decay * decay * third


def hub_free(layout: Layout) -> BoolArray:
    hub = np.zeros(layout.n_nodes, dtype=np.bool_)
    hub[layout.hub] = True
    return layout.avoiding(hub)


def from_hub(layout: Layout, weights: FloatArray, impulse: FloatArray) -> FloatArray:
    return masked(weights * impulse[:, None], layout.from_hub()) @ layout.scatter


def demand(layout: Layout, base: FloatArray, magnitude: FloatArray) -> FloatArray:
    mask = layout.from_hub() & layout.of_type(EdgeType.SUPPLIER)
    return masked(-base * magnitude[:, None], mask) @ layout.scatter
