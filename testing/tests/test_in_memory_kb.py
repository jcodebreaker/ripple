from ripple_contracts.enums import ShockClass
from ripple_testing.mini_kb import load_mini_kb


def test_mini_kb_is_marked_synthetic_and_sized() -> None:
    data = load_mini_kb()
    assert data.synthetic is True
    assert len(data.entities) >= 13
    assert len(data.edges) >= 16
    for shock_class in ShockClass:
        assert len([e for e in data.events if e.shock_class == shock_class]) >= 6
