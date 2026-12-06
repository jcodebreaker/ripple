import pytest

from ripple_contracts.enums import EdgeType
from ripple_contracts.refs import (
    PRICED_IN,
    EdgeId,
    EdgeSlot,
    PolicySlot,
    parse_slot_ref,
)
from ripple_contracts.value_refs import (
    FINAL,
    BaselineValue,
    DriverValue,
    EffectValue,
    McapValue,
    ScenarioValue,
    ShareValue,
    SlotValue,
    TotalValue,
    parse_value_ref,
)

EDGE = EdgeId("nvda", "tsmc", EdgeType.SUPPLIER)


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("shock:priced_in", PRICED_IN),
        ("player:peer_buyers:policy", PolicySlot("peer_buyers")),
    ],
)
def test_slot_refs_round_trip(text: str, ref: object) -> None:
    assert parse_slot_ref(text) == ref
    assert str(ref) == text


@pytest.mark.parametrize(
    "text",
    ["shock:size", "edge:nvda>tsmc:Partner:exposure", "player:Peer:policy"],
)
def test_bad_slot_refs(text: str) -> None:
    assert parse_slot_ref(text) is None


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("n:tsmc:e:p50:final", EffectValue("tsmc", "p50", FINAL)),
        ("n:tsmc:t:p95:12", TotalValue("tsmc", "p95", 12)),
        ("n:tsmc:b:final", BaselineValue("tsmc", FINAL)),
        ("n:tsmc:d:0", DriverValue("tsmc", 0)),
        ("n:tsmc:mcap", McapValue("tsmc")),
        ("s:edge:nvda>tsmc:supplier:exposure", SlotValue(EdgeSlot(EDGE, "exposure"))),
        ("p:peer_buyers:hold", ShareValue("peer_buyers", "hold")),
        ("sc:hold:hub", ScenarioValue("hold", "hub")),
    ],
)
def test_value_refs_round_trip(text: str, ref: object) -> None:
    assert parse_value_ref(text) == ref
    assert str(ref) == text


@pytest.mark.parametrize(
    "text",
    [
        "x:nvda",
        "n:tsmc:e:p51:final",
        "n:tsmc:t:p25:final",
        "n:tsmc:e:p50:03",
        "n:tsmc:e:p50",
        "sc:hold:x",
        " n:tsmc:mcap",
    ],
)
def test_bad_value_refs(text: str) -> None:
    assert parse_value_ref(text) is None
