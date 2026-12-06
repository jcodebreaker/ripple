from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ripple_contracts.enums import EdgeType
from ripple_contracts.refs import (
    EDGE_FIELDS,
    SHOCK_FIELDS,
    THEME_FIELDS,
    EdgeId,
    EdgeSlot,
    PolicySlot,
    ShockSlot,
    SlotRef,
    ThemeSlot,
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
    EffectValue,
    McapValue,
    ScenarioValue,
    ShareValue,
    SlotValue,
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
    st.builds(ThemeSlot, st.sampled_from(THEME_FIELDS)),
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
    ("parse", "text"),
    [
        (parse_edge_id, "nvda>tsmc"),
        (parse_edge_id, "a>b>c:supplier"),
        (parse_edge_id, "a>b:supplier:"),
        (parse_value_ref, "n:x:d:final"),
        (parse_value_ref, "s:edge:a>b>c:supplier:exposure"),
        (parse_slot_ref, "edge:a>b:supplier:exposure:"),
    ],
)
def test_malformed_texts_do_not_parse(parse: Callable[[str], object], text: str) -> None:
    assert parse(text) is None


@pytest.mark.parametrize(
    "build",
    [
        lambda: PolicySlot("Peer"),
        lambda: PolicySlot(""),
        lambda: PolicySlot("a:b"),
        lambda: EdgeId("NVDA", "tsmc", EdgeType.SUPPLIER),
        lambda: EdgeId("a>b", "tsmc", EdgeType.SUPPLIER),
        lambda: EffectValue("tsmc", "p50", -1),
        lambda: McapValue("TSMC"),
        lambda: ShareValue("peer", "Hold"),
    ],
)
def test_invalid_refs_cannot_be_built(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match="not a valid"):
        build()
