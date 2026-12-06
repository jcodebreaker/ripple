from dataclasses import dataclass

import numpy as np

from ripple_contracts.models import Edge
from ripple_data.killtest.models import EDGE_TYPES, FloatArray


@dataclass(frozen=True)
class Graph:
    ids: tuple[str, ...]
    index: dict[str, int]
    strength: dict[str, FloatArray]

    def rows(self, names: tuple[str, ...]) -> list[int]:
        return [self.index[n] for n in names]

    def first_hop(self, hub: str, names: tuple[str, ...]) -> dict[str, FloatArray]:
        rows = self.rows(names)
        column = self.index[hub]
        return {t: self.strength[t][rows, column] for t in EDGE_TYPES}

    def relabelled(self, mapping: dict[str, str]) -> "Graph":
        target = np.array([self.index[mapping.get(i, i)] for i in self.ids], dtype=np.int64)
        grid = np.ix_(target, target)
        strength = {}
        for edge_type, matrix in self.strength.items():
            moved = np.zeros_like(matrix)
            moved[grid] = matrix
            strength[edge_type] = moved
        return Graph(self.ids, self.index, strength)


def build_graph(ids: list[str], edges: list[Edge], alpha: float) -> Graph:
    index = {entity_id: i for i, entity_id in enumerate(ids)}
    size = len(ids)
    strength = {t: np.zeros((size, size), dtype=np.float64) for t in EDGE_TYPES}
    for edge in edges:
        if edge.src_id not in index or edge.dst_id not in index:
            continue
        dst, src = index[edge.dst_id], index[edge.src_id]
        sign = 2.0 * edge.sign_prior - 1.0
        strength[edge.type.value][dst, src] += sign * edge.p_exists * edge.exposure_mean**alpha
    return Graph(tuple(ids), index, strength)


def permutations(ids: list[str], hubs: set[str], draws: int, seed: int) -> list[dict[str, str]]:
    rng = np.random.default_rng(seed)
    movable = [i for i in ids if i not in hubs]
    found = []
    for _ in range(draws):
        shuffled = [movable[k] for k in rng.permutation(len(movable))]
        found.append(dict(zip(movable, shuffled, strict=True)))
    return found
