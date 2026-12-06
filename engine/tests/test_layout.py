from ripple_contracts.models import ScenarioSpec
from ripple_engine.kernels.layout import build_layout


def test_layout_drops_duplicates_and_loops(key_spec: ScenarioSpec) -> None:
    loop = key_spec.edges[0].model_copy(update={"dst_id": key_spec.edges[0].src_id})
    spec = key_spec.model_copy(update={"edges": [*key_spec.edges, key_spec.edges[0], loop]})
    assert len(build_layout(spec).edges) == len(key_spec.edges)
