from typing import Literal

import numpy as np

from ripple_contracts.enums import PolicySource, SeverityBucket, SlotKind, SlotStatus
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
from ripple_contracts.registry import PlayerRule
from ripple_engine.arrays import FloatArray

type ActionId = Literal["hold", "trim", "counter"]

ACTION_IDS: tuple[ActionId, ...] = ("hold", "trim", "counter")
BUCKETS = (SeverityBucket.MILD, SeverityBucket.MODERATE, SeverityBucket.SEVERE)
POLICY_CONFIDENCE = 0.3
POLICY_N_EFF = 3.0


def _linked(rule: PlayerRule, hub: str, edges: list[Edge]) -> set[str] | None:
    if not rule.into_origin:
        return None
    return {e.src_id for e in edges if e.dst_id == hub and e.type == rule.buys_through}


def members(
    shock: Shock, entities: list[Entity], edges: list[Edge], rule: PlayerRule
) -> list[Entity]:
    hub = shock.target_id
    linked = _linked(rule, hub, edges)
    roles = set(rule.member_roles)
    return [
        e
        for e in entities
        if e.role_class in roles
        and e.entity_id != hub
        and (linked is None or e.entity_id in linked)
    ]


def actions() -> list[ActionDef]:
    return [ActionDef(action_id=a, label="", description="") for a in ACTION_IDS]


def build_player(
    shock: Shock,
    entities: list[Entity],
    edges: list[Edge],
    rule: PlayerRule | None,
) -> Player | None:
    if rule is None:
        return None
    chosen = sorted(members(shock, entities, edges, rule), key=lambda e: e.entity_id)
    if not chosen:
        return None
    return Player(
        player_id=rule.id,
        name="",
        who="",
        member_ids=[m.entity_id for m in chosen],
        sees="",
        actions=actions(),
        decision_t_hours=rule.decision_hours,
    )


def base_rate_policy(rule: PlayerRule, blend_lambda: float) -> PolicyTable:
    rows = [
        PolicyRow(
            bucket=r.bucket,
            probs=list(r.probs),
            rationale="",
            precedent="",
        )
        for r in rule.base_rates
    ]
    return PolicyTable(
        player_id=rule.id,
        action_ids=list(ACTION_IDS),
        rows=rows,
        source=PolicySource.BASE_RATE,
        blend_lambda=blend_lambda,
    )


def player_policy_slot(player: Player, rule: PlayerRule, blend_lambda: float) -> Slot:
    return Slot(
        slot_id=str(PolicySlot(player.player_id)),
        kind=SlotKind.PLAYER_POLICY,
        subject_id=player.player_id,
        label="",
        policy=base_rate_policy(rule, blend_lambda),
        confidence=POLICY_CONFIDENCE,
        n_eff=POLICY_N_EFF,
        status=SlotStatus.KB,
    )


def _row_probs(table: PolicyTable, rule: PlayerRule, bucket: SeverityBucket) -> FloatArray:
    row = next((r for r in table.rows if r.bucket == bucket), None)
    if row is None:
        return np.array(next(r.probs for r in rule.base_rates if r.bucket == bucket))
    by_action = dict(zip(table.action_ids, row.probs, strict=True))
    return np.array([by_action.get(a, 0.0) for a in ACTION_IDS])


def policy_matrix(table: PolicyTable, rule: PlayerRule) -> FloatArray:
    rows = []
    for bucket in BUCKETS:
        probs = _row_probs(table, rule, bucket)
        total = float(probs.sum())
        rows.append(probs / total if total > 0.0 else np.array([1.0, 0.0, 0.0]))
    return np.array(rows)
