import pytest
from pydantic import TypeAdapter, ValidationError

from ripple_contracts.world import (
    Channel,
    Horizon,
    WorldChannelValue,
    WorldRecordValue,
    WorldTargetValue,
    WorldValueRef,
    WorldValueText,
    format_world_value,
    parse_world_value,
)

GOOD: list[tuple[str, WorldValueRef]] = [
    (
        "world:yours:target:stk_northwind_air:h5:p50",
        WorldTargetValue("yours", "stk_northwind_air", Horizon.H5, "p50"),
    ),
    (
        "world:escalation:channel:natural_gas:h20:p90",
        WorldChannelValue("escalation", Channel.NATURAL_GAS, Horizon.H20, "p90"),
    ),
    (
        "world:de_escalation:record:idx_sp500:amber_gate_clash_2018_07:h1",
        WorldRecordValue("de_escalation", "idx_sp500", "amber_gate_clash_2018_07", Horizon.H1),
    ),
]
BAD = [
    "world:yours:target:stk_a:h5",
    "world:yours:target:stk_a:h5:p50:extra",
    "world:yours:target:stk_a:h2:p50",
    "world:yours:target:stk_a:h5:p05",
    "world:yours:target:Stk_A:h5:p50",
    "world:yours:channel:coffee:h5:p50",
    "world:yours:record:stk_a:h5",
    "world::target:stk_a:h5:p50",
    "World:yours:target:stk_a:h5:p50",
    "n:stk_a:t:p50:final",
    "world",
]


@pytest.mark.parametrize(("text", "ref"), GOOD)
def test_world_value_ids_round_trip(text: str, ref: WorldValueRef) -> None:
    assert parse_world_value(text) == ref
    assert format_world_value(ref) == text
    adapter: TypeAdapter[WorldValueRef] = TypeAdapter(WorldValueText)
    assert adapter.dump_python(adapter.validate_python(text)) == text


@pytest.mark.parametrize("text", BAD)
def test_malformed_world_value_ids_are_refused(text: str) -> None:
    assert parse_world_value(text) is None
    with pytest.raises(ValidationError, match="not a world value id"):
        TypeAdapter(WorldValueText).validate_python(text)


def test_world_values_refuse_bad_parts_when_built_directly() -> None:
    with pytest.raises(ValueError, match="not a valid world target value"):
        WorldTargetValue("Yours", "stk_a", Horizon.H5, "p50")
    with pytest.raises(ValueError, match="not a valid world record value"):
        WorldRecordValue("yours", "stk_a", "bad:id", Horizon.H5)
