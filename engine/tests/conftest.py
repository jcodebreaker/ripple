from collections.abc import Callable

import pytest

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import PRICED_IN, PolicySlot
from ripple_engine.spec.build import with_hash
from ripple_testing.specs import load_spec


def _without_slot(spec: ScenarioSpec, slot_id: str) -> ScenarioSpec:
    return spec.model_copy(update={"slots": [s for s in spec.slots if s.slot_id != slot_id]})


def _with_members(spec: ScenarioSpec, member_ids: list[str]) -> ScenarioSpec:
    player = spec.players[0].model_copy(update={"member_ids": member_ids})
    return spec.model_copy(update={"players": [player]})


def _policy_slot(spec: ScenarioSpec) -> str:
    return str(PolicySlot(spec.players[0].player_id))


def _with_empty_policy(spec: ScenarioSpec) -> ScenarioSpec:
    slot_id = _policy_slot(spec)
    slots = [
        s.model_copy(update={"policy": None}) if s.slot_id == slot_id else s for s in spec.slots
    ]
    return spec.model_copy(update={"slots": slots})


BREAKS: dict[str, tuple[Callable[[ScenarioSpec], ScenarioSpec], str]] = {
    "missing_parameter": (
        lambda s: s.model_copy(update={"params": [p for p in s.params if p.name != "m_ref"]}),
        "m_ref",
    ),
    "missing_slot": (lambda s: _without_slot(s, str(PRICED_IN)), "shock:priced_in"),
    "missing_edge_slot": (
        lambda s: _without_slot(s, f"edge:{s.edges[0].edge_id}:exposure"),
        "no distribution for slot edge:",
    ),
    "unreadable_slot_id": (
        lambda s: s.model_copy(
            update={"slots": [*s.slots, s.slots[0].model_copy(update={"slot_id": "shock:size"})]}
        ),
        "shock:size",
    ),
    "empty_grid": (lambda s: s.model_copy(update={"grid": []}), "no time grid"),
    "player_without_policy": (lambda s: _without_slot(s, _policy_slot(s)), "no policy slot"),
    "player_policy_is_empty": (_with_empty_policy, "no policy slot"),
    "player_without_members": (lambda s: _with_members(s, []), "no members"),
    "player_with_duplicate_members": (
        lambda s: _with_members(s, ["meta", "meta"]),
        "duplicate members",
    ),
    "player_outside_the_spec": (
        lambda s: _with_members(s, [*s.players[0].member_ids, "googl"]),
        "outside the spec: googl",
    ),
    "player_is_the_shocked_company": (lambda s: _with_members(s, ["nvda"]), "the shocked company"),
    "missing_hub": (lambda s: s.model_copy(update={"nodes": s.nodes[1:]}), "each node once"),
}

EVERY_SHOCK_CLASS = ("missing_slot", "player_without_policy", "player_policy_is_empty")

CASES: list[tuple[str, ShockClass]] = [
    *((name, ShockClass.KEY_PERSON_DEPARTURE) for name in sorted(BREAKS)),
    *((name, ShockClass.CUSTOMER_SPEND_CUT) for name in EVERY_SHOCK_CLASS),
]


def _broken(name: str, shock_class: ShockClass) -> tuple[ScenarioSpec, str]:
    breaks, problem = BREAKS[name]
    return with_hash(breaks(load_spec(shock_class))), problem


@pytest.fixture(scope="session")
def key_spec() -> ScenarioSpec:
    return load_spec(ShockClass.KEY_PERSON_DEPARTURE)


@pytest.fixture(scope="session")
def cut_spec() -> ScenarioSpec:
    return load_spec(ShockClass.CUSTOMER_SPEND_CUT)


@pytest.fixture(scope="session", params=list(ShockClass))
def any_spec(request: pytest.FixtureRequest) -> ScenarioSpec:
    shock_class: ShockClass = request.param
    return load_spec(shock_class)


@pytest.fixture(params=CASES, ids=[f"{name}-{shock.value}" for name, shock in CASES])
def invalid_spec(request: pytest.FixtureRequest) -> tuple[ScenarioSpec, str]:
    name, shock_class = request.param
    return _broken(name, shock_class)


@pytest.fixture
def invalid_specs() -> list[tuple[ScenarioSpec, str]]:
    return [_broken(name, shock_class) for name, shock_class in CASES]
