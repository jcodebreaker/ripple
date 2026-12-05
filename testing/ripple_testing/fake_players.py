from typing import Literal

from ripple_contracts.enums import (
    EdgeType,
    PolicySource,
    RoleClass,
    SeverityBucket,
    ShockClass,
    SlotKind,
    SlotStatus,
)
from ripple_contracts.models import (
    ActionDef,
    Edge,
    Entity,
    Player,
    PolicyRow,
    PolicyTable,
    Shock,
    Slot,
)
from ripple_contracts.refs import PolicySlot

PLAYER_ID = "peer_buyers"
BUYER_ROLES = frozenset({RoleClass.CLOUD_BUYER, RoleClass.DEVICE_MAKER})
BASE_RATES = (
    (SeverityBucket.MILD, (0.85, 0.10, 0.05)),
    (SeverityBucket.MODERATE, (0.70, 0.20, 0.10)),
    (SeverityBucket.SEVERE, (0.50, 0.30, 0.20)),
)
type ActionId = Literal["hold", "trim", "counter"]

KEY_PERSON_ACTIONS: tuple[tuple[ActionId, str, str], ...] = (
    ("hold", "Keep orders steady", "No change to orders."),
    ("trim", "Slow some orders", "Each member cuts purchases from the company."),
    ("counter", "Move orders to rivals", "Each member shifts purchases to rivals."),
)
SPEND_CUT_ACTIONS: tuple[tuple[ActionId, str, str], ...] = (
    ("hold", "Keep spending plans", "No change to spending."),
    ("trim", "Follow with cuts", "Each member cuts spend with its suppliers."),
    ("counter", "Step in", "Each member raises spend with its suppliers."),
)


def policy_slot_id() -> str:
    return str(PolicySlot(PLAYER_ID))


def _members(shock: Shock, entities: list[Entity], edges: list[Edge]) -> list[Entity]:
    hub = shock.target_id
    if shock.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        buyers = {e.src_id for e in edges if e.dst_id == hub and e.type == EdgeType.SUPPLIER}
        return [e for e in entities if e.entity_id in buyers and e.role_class in BUYER_ROLES]
    return [e for e in entities if e.role_class == RoleClass.CLOUD_BUYER and e.entity_id != hub]


def _actions(shock_class: ShockClass) -> list[ActionDef]:
    table = (
        KEY_PERSON_ACTIONS if shock_class == ShockClass.KEY_PERSON_DEPARTURE else SPEND_CUT_ACTIONS
    )
    return [ActionDef(action_id=a, label=label, description=d) for a, label, d in table]


def _name(shock_class: ShockClass, members: list[Entity]) -> str:
    if shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        return "Other cloud buyers"
    if any(m.role_class == RoleClass.CLOUD_BUYER for m in members):
        return "Cloud buyers"
    return "Big customers"


def build_player(shock: Shock, entities: list[Entity], edges: list[Edge]) -> Player | None:
    members = _members(shock, entities, edges)
    if not members:
        return None
    return Player(
        player_id=PLAYER_ID,
        name=_name(shock.shock_class, members),
        who=", ".join(m.short_name for m in members),
        member_ids=[m.entity_id for m in members],
        sees="Risk to the supply and demand their plans depend on.",
        actions=_actions(shock.shock_class),
        decision_t_hours=48.0,
    )


def base_rate_policy() -> PolicyTable:
    rows = [
        PolicyRow(bucket=b, probs=list(p), rationale="Documented prior.", precedent="Base rate")
        for b, p in BASE_RATES
    ]
    return PolicyTable(
        player_id=PLAYER_ID,
        action_ids=["hold", "trim", "counter"],
        rows=rows,
        source=PolicySource.BASE_RATE,
        blend_lambda=0.5,
    )


def policy_slot(player: Player) -> Slot:
    return Slot(
        slot_id=policy_slot_id(),
        kind=SlotKind.PLAYER_POLICY,
        subject_id=player.player_id,
        label=f"How {player.name.lower()} respond",
        policy=base_rate_policy(),
        confidence=0.3,
        n_eff=3.0,
        status=SlotStatus.KB,
    )
