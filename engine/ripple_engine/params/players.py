from typing import Literal

import numpy as np

from ripple_contracts.enums import (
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
from ripple_engine.arrays import FloatArray
from ripple_engine.params.registry import PlayerRule

type ActionId = Literal["hold", "trim", "counter"]

PLAYER_ID = "peer_buyers"
ACTION_IDS: tuple[ActionId, ...] = ("hold", "trim", "counter")
BUCKETS = (SeverityBucket.MILD, SeverityBucket.MODERATE, SeverityBucket.SEVERE)
MEMBER_ROLES = {
    ShockClass.KEY_PERSON_DEPARTURE: frozenset({RoleClass.CLOUD_BUYER, RoleClass.DEVICE_MAKER}),
    ShockClass.CUSTOMER_SPEND_CUT: frozenset({RoleClass.CLOUD_BUYER}),
}
DECISION_HOURS = 48.0
POLICY_CONFIDENCE = 0.3
POLICY_N_EFF = 3.0
BASE_RATES: dict[SeverityBucket, tuple[tuple[float, float, float], str]] = {
    SeverityBucket.MILD: ((0.85, 0.10, 0.05), "Orders are committed quarters ahead."),
    SeverityBucket.MODERATE: ((0.70, 0.20, 0.10), "Some buyers hedge their supply risk."),
    SeverityBucket.SEVERE: ((0.50, 0.30, 0.20), "A long disruption invites second sourcing."),
}
ACTION_TEXT: dict[ShockClass, tuple[tuple[str, str], ...]] = {
    ShockClass.KEY_PERSON_DEPARTURE: (
        ("Keep orders steady", "No change to orders."),
        ("Slow some orders", "Each buyer cuts some purchases from the company."),
        ("Move orders to rivals", "Each buyer cuts purchases and shifts them to rivals."),
    ),
    ShockClass.CUSTOMER_SPEND_CUT: (
        ("Keep spending plans", "No change to spending."),
        ("Follow with cuts", "Each buyer cuts some spending with its suppliers."),
        ("Step in", "Each buyer raises some spending with its suppliers."),
    ),
}
SEES = {
    ShockClass.KEY_PERSON_DEPARTURE: "Risk to what they buy from {hub}.",
    ShockClass.CUSTOMER_SPEND_CUT: "{hub} pulling back, and what it says about demand.",
}


def _linked(rule: PlayerRule, hub: str, edges: list[Edge]) -> set[str] | None:
    if not rule.into_origin:
        return None
    return {e.src_id for e in edges if e.dst_id == hub and e.type == rule.buys_through}


def members(
    shock: Shock, entities: list[Entity], edges: list[Edge], rule: PlayerRule
) -> list[Entity]:
    hub = shock.target_id
    linked = _linked(rule, hub, edges)
    roles = MEMBER_ROLES[shock.shock_class]
    return [
        e
        for e in entities
        if e.role_class in roles
        and e.entity_id != hub
        and (linked is None or e.entity_id in linked)
    ]


def _name(shock_class: ShockClass, chosen: list[Entity]) -> str:
    if shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        return "Other cloud buyers"
    if any(m.role_class == RoleClass.CLOUD_BUYER for m in chosen):
        return "Cloud buyers"
    return "Big customers"


def actions(shock_class: ShockClass) -> list[ActionDef]:
    return [
        ActionDef(action_id=a, label=label, description=text)
        for a, (label, text) in zip(ACTION_IDS, ACTION_TEXT[shock_class], strict=True)
    ]


def build_player(
    shock: Shock, entities: list[Entity], edges: list[Edge], rule: PlayerRule
) -> Player | None:
    chosen = sorted(members(shock, entities, edges, rule), key=lambda e: e.entity_id)
    if not chosen:
        return None
    hub = next((e.short_name for e in entities if e.entity_id == shock.target_id), "the company")
    return Player(
        player_id=PLAYER_ID,
        name=_name(shock.shock_class, chosen),
        who=", ".join(m.short_name for m in chosen),
        member_ids=[m.entity_id for m in chosen],
        sees=SEES[shock.shock_class].format(hub=hub),
        actions=actions(shock.shock_class),
        decision_t_hours=DECISION_HOURS,
    )


def base_rate_policy(blend_lambda: float) -> PolicyTable:
    rows = [
        PolicyRow(bucket=b, probs=list(p), rationale=why, precedent="Base rate")
        for b, (p, why) in BASE_RATES.items()
    ]
    return PolicyTable(
        player_id=PLAYER_ID,
        action_ids=list(ACTION_IDS),
        rows=rows,
        source=PolicySource.BASE_RATE,
        blend_lambda=blend_lambda,
    )


def player_policy_slot(player: Player, blend_lambda: float) -> Slot:
    return Slot(
        slot_id=str(PolicySlot(player.player_id)),
        kind=SlotKind.PLAYER_POLICY,
        subject_id=player.player_id,
        label=f"How {player.name.lower()} respond",
        policy=base_rate_policy(blend_lambda),
        confidence=POLICY_CONFIDENCE,
        n_eff=POLICY_N_EFF,
        status=SlotStatus.KB,
    )


def _row_probs(table: PolicyTable, bucket: SeverityBucket) -> FloatArray:
    row = next((r for r in table.rows if r.bucket == bucket), None)
    if row is None:
        return np.array(BASE_RATES[bucket][0])
    by_action = dict(zip(table.action_ids, row.probs, strict=True))
    return np.array([by_action.get(a, 0.0) for a in ACTION_IDS])


def policy_matrix(table: PolicyTable) -> FloatArray:
    rows = []
    for bucket in BUCKETS:
        probs = _row_probs(table, bucket)
        total = float(probs.sum())
        rows.append(probs / total if total > 0.0 else np.array([1.0, 0.0, 0.0]))
    return np.array(rows)
