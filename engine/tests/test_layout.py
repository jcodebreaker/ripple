import numpy as np
import pytest

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.layout import build_layout


def test_layout_indexes_nodes_and_edges(key_spec: ScenarioSpec) -> None:
    layout = build_layout(key_spec)
    assert layout.node_ids[layout.hub] == "nvda"
    assert layout.n_nodes == len(key_spec.nodes)
    assert len(layout.edges) == len(key_spec.edges)
    assert np.all(layout.scatter.sum(axis=1) == 1.0)
    assert layout.of_kinds(EdgeType.RIVAL).sum() == 3
    assert layout.from_hub().sum() == 8
    assert layout.index("tsmc") == layout.node_ids.index("tsmc")
    assert layout.sessions[-1] == 21.0
    assert layout.sessions[1] == pytest.approx(0.25 / 23.5)


def test_layout_drops_duplicates_and_loops(key_spec: ScenarioSpec) -> None:
    loop = key_spec.edges[0].model_copy(update={"dst_id": key_spec.edges[0].src_id})
    spec = key_spec.model_copy(update={"edges": [*key_spec.edges, key_spec.edges[0], loop]})
    assert len(build_layout(spec).edges) == len(key_spec.edges)


def test_layout_needs_the_hub(key_spec: ScenarioSpec) -> None:
    with pytest.raises(InvalidSpecError):
        build_layout(key_spec.model_copy(update={"nodes": key_spec.nodes[1:]}))
