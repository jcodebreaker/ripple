from collections.abc import Callable
from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ripple_contracts.enums import EdgeType
from ripple_contracts.refs import (
    EDGE_FIELDS,
    SHOCK_FIELDS,
    EdgeField,
    EdgeId,
    EdgeSlot,
    PolicySlot,
    ShockField,
    ShockSlot,
    SlotRef,
    parse_edge_id,
    parse_slot_ref,
)
from ripple_contracts.value_refs import (
    EFFECT_QUANTILES,
    FINAL,
    SCENARIO_FIELDS,
    TOTAL_QUANTILES,
    BaselineValue,
    DriverValue,
    EffectQuantile,
    EffectValue,
    McapValue,
    ScenarioField,
    ScenarioValue,
    ShareValue,
    SlotValue,
    TotalQuantile,
    TotalValue,
    ValueRef,
    parse_value_ref,
)

NAMES = st.from_regex(r"[a-z0-9_.-]{1,12}", fullmatch=True)
INDEXES = st.integers(min_value=0, max_value=10**6)
GRID = st.one_of(st.just(FINAL), INDEXES)
EDGES = st.builds(EdgeId, NAMES, NAMES, st.sampled_from(list(EdgeType)))
SLOTS: st.SearchStrategy[SlotRef] = st.one_of(
    st.builds(ShockSlot, st.sampled_from(SHOCK_FIELDS)),
    st.builds(EdgeSlot, EDGES, st.sampled_from(EDGE_FIELDS)),
    st.builds(PolicySlot, NAMES),
)
VALUES: st.SearchStrategy[ValueRef] = st.one_of(
    st.builds(EffectValue, NAMES, st.sampled_from(EFFECT_QUANTILES), GRID),
    st.builds(TotalValue, NAMES, st.sampled_from(TOTAL_QUANTILES), GRID),
    st.builds(BaselineValue, NAMES, GRID),
    st.builds(DriverValue, NAMES, INDEXES),
    st.builds(McapValue, NAMES),
    st.builds(SlotValue, SLOTS),
    st.builds(ShareValue, NAMES, NAMES),
    st.builds(ScenarioValue, NAMES, st.sampled_from(SCENARIO_FIELDS)),
)
NOISE = st.text(alphabet="nsepdtbcmaflixoryuhkv0123456789_.->:Ab", max_size=40)
PREFIXES = st.sampled_from(["", "n:", "s:", "p:", "sc:", "shock:", "edge:", "player:"])
TEXTS = st.one_of(
    VALUES.map(str),
    st.builds(lambda head, tail: head + tail, PREFIXES, NOISE),
    st.builds(lambda ref, tail: str(ref) + tail, VALUES, st.sampled_from([":", ":x", ">", "A"])),
)


@given(SLOTS)
def test_slot_refs_survive_text(ref: SlotRef) -> None:
    assert parse_slot_ref(str(ref)) == ref


@given(VALUES)
def test_value_refs_survive_text(ref: ValueRef) -> None:
    assert parse_value_ref(str(ref)) == ref


@given(TEXTS)
def test_text_that_parses_is_canonical(text: str) -> None:
    value = parse_value_ref(text)
    assert value is None or str(value) == text
    slot = parse_slot_ref(text)
    assert slot is None or str(slot) == text


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("n:brk.b:mcap", McapValue("brk.b")),
        ("n:sk-hynix:e:p50:3", EffectValue("sk-hynix", "p50", 3)),
        ("p:peer-buyers:hold.1", ShareValue("peer-buyers", "hold.1")),
        (
            "s:edge:brk.b>sk-hynix:customer:exists",
            SlotValue(EdgeSlot(EdgeId("brk.b", "sk-hynix", EdgeType.CUSTOMER), "exists")),
        ),
    ],
)
def test_dots_and_dashes_are_names(text: str, ref: ValueRef) -> None:
    assert parse_value_ref(text) == ref
    assert str(ref) == text


@pytest.mark.parametrize(
    "text",
    ["a>b>c", "a>b>c:supplier", "a>b:supplier:", "a>b:supplier:x", ">b:supplier", "a>:rival"],
)
def test_bad_edge_ids(text: str) -> None:
    assert parse_edge_id(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "n:x:d:final",
        "n:x:mcap:",
        "n:x:e:p50:final:",
        "s:shock:priced_in:",
        "s:edge:a>b>c:supplier:exposure",
        "p:peer_buyers:hold:",
        "sc:hold:p:",
    ],
)
def test_bad_value_texts(text: str) -> None:
    assert parse_value_ref(text) is None


@pytest.mark.parametrize(
    "text",
    ["shock:priced_in:", "edge:a>b:supplier:exposure:", "player:peer_buyers:policy:"],
)
def test_trailing_colons_are_not_slots(text: str) -> None:
    assert parse_slot_ref(text) is None


EDGE = EdgeId("nvda", "tsmc", EdgeType.SUPPLIER)


@pytest.mark.parametrize(
    "build",
    [
        lambda: PolicySlot("Peer"),
        lambda: PolicySlot(""),
        lambda: PolicySlot("a:b"),
        lambda: EdgeId("NVDA", "tsmc", EdgeType.SUPPLIER),
        lambda: EdgeId("a>b", "tsmc", EdgeType.SUPPLIER),
        lambda: EdgeId("nvda", "tsmc", cast(EdgeType, "supplier")),
        lambda: ShockSlot(cast(ShockField, "size")),
        lambda: EdgeSlot(EDGE, cast(EdgeField, "weight")),
        lambda: EdgeSlot(cast(EdgeId, "nvda>tsmc:supplier"), "exposure"),
        lambda: EffectValue("tsmc", cast(EffectQuantile, "p51"), 0),
        lambda: EffectValue("tsmc", "p50", -1),
        lambda: TotalValue("tsmc", cast(TotalQuantile, "p25"), FINAL),
        lambda: BaselineValue("tsmc", cast(int, "FINAL")),
        lambda: DriverValue("tsmc", True),
        lambda: McapValue("TSMC"),
        lambda: SlotValue(cast(SlotRef, "shock:priced_in")),
        lambda: ShareValue("peer", "Hold"),
        lambda: ScenarioValue("hold", cast(ScenarioField, "x")),
    ],
)
def test_invalid_refs_cannot_be_built(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match="not a valid"):
        build()
