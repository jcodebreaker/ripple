from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from ripple_contracts.models import Edge
from ripple_contracts.registry import LinkKind
from ripple_engine.arrays import FloatArray, IntArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.hub_reaction import observed_move
from ripple_engine.kernels.layout import build_links
from ripple_engine.kernels.pass_through import (
    free_weights,
    from_hub,
    kind_matrix,
    link_weights,
    propagate,
)
from ripple_engine.kernels.sector import followed, sector_exposure
from ripple_engine.params.registry import Registry

__all__ = [
    "Arm",
    "Channel",
    "Compiled",
    "HubScenario",
    "LinkKind",
    "Points",
    "Registry",
    "compile_scenario",
]

type Channel = Literal["sector", "links"]


@dataclass(frozen=True)
class Arm:
    registry: Registry
    channels: tuple[Channel, ...]


@dataclass(frozen=True)
class HubScenario:
    node_ids: tuple[str, ...]
    hub: str
    edges: tuple[Edge, ...]
    names: tuple[str, ...]
    beta_sector: FloatArray
    move: float


@dataclass(frozen=True)
class Points:
    kappas: Mapping[str, FloatArray]
    phi: FloatArray | None
    alpha: float
    delta: float


def _sign(kind: LinkKind, edge: Edge) -> float:
    return 2.0 * edge.sign_prior - 1.0 if kind.sign == "from_input" else 1.0


def _batch(points: Points, arm: Arm) -> int:
    sizes = {k.size for k in points.kappas.values()}
    if points.phi is not None:
        sizes.add(points.phi.size)
    if len(sizes) != 1:
        raise InvalidSpecError(f"every kappa and phi needs the same number of rows, not {sizes}")
    if "sector" in arm.channels and points.phi is None:
        raise InvalidSpecError("a sector channel needs phi")
    return sizes.pop()


class Compiled:
    def __init__(self, scenario: HubScenario, arm: Arm) -> None:
        if not arm.channels:
            raise InvalidSpecError("an arm needs at least one channel")
        if len(scenario.beta_sector) != len(scenario.names):
            raise InvalidSpecError("the scenario needs one sector beta per scored name")
        self.arm = arm
        self._links = build_links(scenario.node_ids, scenario.hub, scenario.edges)
        self._index = {k: i for i, k in enumerate(scenario.node_ids)}
        self._read = self._rows(scenario.names)
        kinds = [arm.registry.link_kind(t) for t in self._links.types]
        edges = self._links.edges
        self._sign = np.array([[_sign(k, e) for k, e in zip(kinds, edges, strict=True)]])
        self._exists = np.array([[e.p_exists for e in edges]])
        self._exposure = np.array([[e.exposure_mean for e in edges]])
        beta = np.zeros(len(scenario.node_ids), dtype=np.float64)
        beta[self._read] = scenario.beta_sector
        self._beta = sector_exposure(beta, self._links.hub)[self._read]
        self._move = scenario.move

    def _rows(self, ids: Sequence[str]) -> IntArray:
        unknown = [i for i in ids if i not in self._index]
        if unknown:
            raise InvalidSpecError(f"{unknown} are not in the scenario")
        return np.array([self._index[i] for i in ids], dtype=np.int64)

    def relabel(self, mappings: Sequence[Mapping[str, str]]) -> IntArray:
        ids = self._links.node_ids
        found = np.full((len(mappings), len(ids)), -1, dtype=np.int64)
        origin = np.arange(len(ids), dtype=np.int64)
        for draw, mapping in enumerate(mappings):
            found[draw, self._rows([mapping.get(i, i) for i in ids])] = origin
        if np.any(found < 0):
            raise InvalidSpecError("a relabelling must map the companies one to one")
        return found

    def _check(self, relabel: IntArray, n: int) -> None:
        nodes = self._links.n_nodes
        rows = relabel.shape[0] if relabel.ndim == 2 else 0
        if rows < 1 or relabel.shape[1] != nodes or (n > 1 and rows not in (1, n)):
            raise InvalidSpecError(f"relabelling rows need {nodes} companies and 1 or {n} rows")
        if np.any(np.sort(relabel, axis=1) != np.arange(nodes)[None, :]):
            raise InvalidSpecError("each relabelling row must be a permutation")
        if np.any(relabel[:, self._links.hub] != self._links.hub):
            raise InvalidSpecError("a relabelling must leave the hub in place")

    def _link_values(self, points: Points, impulse: FloatArray) -> FloatArray:
        links, registry = self._links, self.arm.registry
        missing = [k.kappa for k in registry.link_kinds if k.kappa not in points.kappas]
        if missing:
            raise InvalidSpecError(f"no values for {missing}")
        kappas = {k.id: points.kappas[k.kappa] for k in registry.link_kinds}
        kappa = kind_matrix(links, kappas, impulse.size)
        weights = link_weights(self._sign, kappa, self._exposure, points.alpha, self._exists)
        first = from_hub(links, weights, impulse)
        delta = np.full(impulse.size, points.delta)
        return propagate(free_weights(links, weights), first, delta, links, registry.hops)

    def evaluate(self, points: Points, relabel: IntArray | None = None) -> FloatArray:
        n = _batch(points, self.arm)
        if relabel is not None:
            self._check(relabel, n)
        impulse = observed_move(self._move, n)
        parts = []
        if "sector" in self.arm.channels and points.phi is not None:
            parts.append(self._beta[None, :] * followed(points.phi, impulse)[:, None])
        if "links" in self.arm.channels:
            values = self._link_values(points, impulse)
            rows = self._read[None, :] if relabel is None else relabel[:, self._read]
            parts.append(np.take_along_axis(values, rows, axis=1))
        total = parts[0]
        for part in parts[1:]:
            total = total + part
        return total


def compile_scenario(scenario: HubScenario, arm: Arm) -> Compiled:
    return Compiled(scenario, arm)
