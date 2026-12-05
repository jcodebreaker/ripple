import pytest

from ripple_contracts.enums import EdgeType
from ripple_contracts.refs import (
    ANALOGUES,
    MAGNITUDE,
    PRICED_IN,
    EdgeId,
    EdgeSlot,
    PolicySlot,
    parse_edge_id,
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
        ("shock:magnitude", MAGNITUDE),
        ("shock:analogues", ANALOGUES),
        ("edge:nvda>tsmc:supplier:exposure", EdgeSlot(EDGE, "exposure")),
        ("edge:nvda>amd:rival:sign", EdgeSlot(EdgeId("nvda", "amd", EdgeType.RIVAL), "sign")),
        ("player:peer_buyers:policy", PolicySlot("peer_buyers")),
    ],
)
def test_slot_refs_round_trip(text: str, ref: object) -> None:
    assert parse_slot_ref(text) == ref
    assert str(ref) == text


@pytest.mark.parametrize(
    "text",
    [
        "",
        "shock",
        "shock:size",
        "edge:nvda>tsmc:supplier:weight",
        "edge:nvda:exposure",
        "edge:nvda>tsmc:partner:exposure",
        "player:Peer:policy",
        "player:peer_buyers:plan",
        "unknown",
    ],
)
def test_bad_slot_refs(text: str) -> None:
    assert parse_slot_ref(text) is None


def test_edge_ids() -> None:
    assert parse_edge_id("nvda>tsmc:supplier") == EDGE
    assert str(EDGE) == "nvda>tsmc:supplier"
    assert parse_edge_id("nvda>tsmc") is None


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("n:tsmc:e:p50:final", EffectValue("tsmc", "p50", FINAL)),
        ("n:tsmc:e:p05:7", EffectValue("tsmc", "p05", 7)),
        ("n:tsmc:t:p95:12", TotalValue("tsmc", "p95", 12)),
        ("n:tsmc:b:final", BaselineValue("tsmc", FINAL)),
        ("n:tsmc:d:0", DriverValue("tsmc", 0)),
        ("n:tsmc:mcap", McapValue("tsmc")),
        ("s:edge:nvda>tsmc:supplier:exposure", SlotValue(EdgeSlot(EDGE, "exposure"))),
        ("s:shock:magnitude", SlotValue(MAGNITUDE)),
        ("p:peer_buyers:hold", ShareValue("peer_buyers", "hold")),
        ("sc:hold:p", ScenarioValue("hold", "p")),
        ("sc:hold:hub", ScenarioValue("hold", "hub")),
    ],
)
def test_value_refs_round_trip(text: str, ref: object) -> None:
    assert parse_value_ref(text) == ref
    assert str(ref) == text


@pytest.mark.parametrize(
    "text",
    [
        "",
        "n",
        "x:nvda",
        "n:tsmc:e:p51:final",
        "n:tsmc:t:p25:final",
        "n:tsmc:e:p50:03",
        "n:tsmc:e:p50:x",
        "n:tsmc:b:-1",
        "n:tsmc:b:x",
        "n:tsmc:d:01",
        "n:tsmc:d:x",
        "n:tsmc:e:p50",
        "n:TSMC:e:p50:final",
        "n:tsmc::p50:final",
        "s:missing",
        "p:peer_buyers",
        "sc:hold:x",
        " n:tsmc:mcap",
    ],
)
def test_bad_value_refs(text: str) -> None:
    assert parse_value_ref(text) is None
