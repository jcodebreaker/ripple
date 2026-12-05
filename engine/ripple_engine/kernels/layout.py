from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import EdgeType, LagClass
from ripple_contracts.models import Edge, ScenarioSpec
from ripple_engine.arrays import BoolArray, FloatArray, IntArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.timing import elapsed_sessions

LAG_ORDER = (LagClass.IMMEDIATE, LagClass.NEXT_SESSION, LagClass.DRIFT)


@dataclass(frozen=True)
class Layout:
    node_ids: tuple[str, ...]
    hub: int
    edges: tuple[Edge, ...]
    src: IntArray
    dst: IntArray
    types: tuple[EdgeType, ...]
    scatter: FloatArray
    onset: FloatArray
    lag: IntArray
    beta_theme: FloatArray
    implied_vol: FloatArray
    idio_vol: FloatArray
    t_hours: FloatArray
    sessions: FloatArray

    @property
    def n_nodes(self) -> int:
        return len(self.node_ids)

    def of_type(self, edge_type: EdgeType) -> BoolArray:
        return np.array([t == edge_type for t in self.types], dtype=np.bool_)

    def from_hub(self) -> BoolArray:
        return np.asarray(self.src == self.hub, dtype=np.bool_)

    def avoiding(self, nodes: BoolArray) -> BoolArray:
        return np.asarray(~(nodes[self.src] | nodes[self.dst]), dtype=np.bool_)

    def index(self, entity_id: str) -> int:
        return self.node_ids.index(entity_id)


def _edges(spec: ScenarioSpec, ids: dict[str, int]) -> tuple[Edge, ...]:
    seen: set[str] = set()
    kept: list[Edge] = []
    for edge in spec.edges:
        if edge.edge_id in seen or edge.src_id == edge.dst_id:
            continue
        if edge.src_id in ids and edge.dst_id in ids:
            seen.add(edge.edge_id)
            kept.append(edge)
    return tuple(kept)


def _scatter(dst: IntArray, n_nodes: int) -> FloatArray:
    scatter = np.zeros((dst.size, n_nodes))
    scatter[np.arange(dst.size), dst] = 1.0
    return scatter


def build_layout(spec: ScenarioSpec) -> Layout:
    node_ids = tuple(n.entity.entity_id for n in spec.nodes)
    ids = {k: i for i, k in enumerate(node_ids)}
    if spec.shock.target_id not in ids or len(ids) != len(node_ids):
        raise InvalidSpecError("the spec must hold each node once, including the shocked company")
    edges = _edges(spec, ids)
    dst = np.array([ids[e.dst_id] for e in edges], dtype=np.int64)
    states = [n.state for n in spec.nodes]
    return Layout(
        node_ids=node_ids,
        hub=ids[spec.shock.target_id],
        edges=edges,
        src=np.array([ids[e.src_id] for e in edges], dtype=np.int64),
        dst=dst,
        types=tuple(e.type for e in edges),
        scatter=_scatter(dst, len(node_ids)),
        onset=np.array([n.onset_hours for n in spec.nodes]),
        lag=np.array([LAG_ORDER.index(n.lag_class) for n in spec.nodes], dtype=np.int64),
        beta_theme=np.array([s.beta_theme for s in states]),
        implied_vol=np.array([s.implied_vol_annual for s in states]),
        idio_vol=np.array([s.idio_vol_daily for s in states]),
        t_hours=np.array([g.t_hours for g in spec.grid]),
        sessions=np.array([elapsed_sessions(g) for g in spec.grid]),
    )
