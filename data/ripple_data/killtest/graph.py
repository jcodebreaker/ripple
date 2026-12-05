from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_data.killtest.models import EDGE_TYPES, FloatArray


@dataclass(frozen=True)
class Graph:
    ids: tuple[str, ...]
    index: dict[str, int]
    strength: dict[str, FloatArray]
    supplier_share: FloatArray

    def rows(self, names: tuple[str, ...]) -> list[int]:
        return [self.index[n] for n in names]

    def first_hop(self, hub: str, names: tuple[str, ...]) -> dict[str, FloatArray]:
        rows = self.rows(names)
        column = self.index[hub]
        return {t: self.strength[t][rows, column] for t in EDGE_TYPES}

    def b2(self, hub: str, names: tuple[str, ...]) -> FloatArray:
        return self.supplier_share[self.rows(names), self.index[hub]]

    def channel(
        self,
        hub: str,
        names: tuple[str, ...],
        kappa: dict[str, float],
        delta: float,
        hops: int,
    ) -> FloatArray:
        matrix = np.zeros_like(self.supplier_share)
        for edge_type in EDGE_TYPES:
            matrix = matrix + kappa.get(edge_type, 0.0) * self.strength[edge_type]
        column = self.index[hub]
        g1 = matrix[:, column].copy()
        reduced = matrix.copy()
        reduced[column, :] = 0.0
        reduced[:, column] = 0.0
        total = g1.copy()
        step = g1
        for hop in range(1, hops):
            step = reduced @ step
            total = total + delta**hop * step
        return total[self.rows(names)]

    def relabelled(self, mapping: dict[str, str]) -> "Graph":
        target = np.array([self.index[mapping.get(i, i)] for i in self.ids], dtype=np.int64)
        grid = np.ix_(target, target)
        strength = {}
        for edge_type, matrix in self.strength.items():
            moved = np.zeros_like(matrix)
            moved[grid] = matrix
            strength[edge_type] = moved
        share = np.zeros_like(self.supplier_share)
        share[grid] = self.supplier_share
        return Graph(self.ids, self.index, strength, share)


def build_graph(ids: list[str], edges: list[Edge], alpha: float) -> Graph:
    index = {entity_id: i for i, entity_id in enumerate(ids)}
    size = len(ids)
    strength = {t: np.zeros((size, size), dtype=np.float64) for t in EDGE_TYPES}
    supplier = np.zeros((size, size), dtype=np.float64)
    for edge in edges:
        if edge.src_id not in index or edge.dst_id not in index:
            continue
        dst, src = index[edge.dst_id], index[edge.src_id]
        sign = 2.0 * edge.sign_prior - 1.0
        strength[edge.type.value][dst, src] += sign * edge.p_exists * edge.exposure_mean**alpha
        if edge.type == EdgeType.SUPPLIER:
            supplier[dst, src] += edge.exposure_mean
    return Graph(tuple(ids), index, strength, supplier)


def permutations(ids: list[str], hubs: set[str], draws: int, seed: int) -> list[dict[str, str]]:
    rng = np.random.default_rng(seed)
    movable = [i for i in ids if i not in hubs]
    found = []
    for _ in range(draws):
        shuffled = [movable[k] for k in rng.permutation(len(movable))]
        found.append(dict(zip(movable, shuffled, strict=True)))
    return found
