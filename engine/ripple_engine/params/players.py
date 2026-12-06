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
from ripple_engine.params.wording import PlayerWording, Wording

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


def actions(wording: PlayerWording) -> list[ActionDef]:
    return [
        ActionDef(action_id=a, label=w.label, description=w.description)
        for a, w in zip(ACTION_IDS, wording.actions, strict=True)
    ]


def build_player(
    shock: Shock,
    entities: list[Entity],
    edges: list[Edge],
    rule: PlayerRule | None,
    wording: PlayerWording | None,
) -> Player | None:
    if rule is None or wording is None:
        return None
    chosen = sorted(members(shock, entities, edges, rule), key=lambda e: e.entity_id)
    if not chosen:
        return None
    hub = next((e.short_name for e in entities if e.entity_id == shock.target_id), "the company")
    return Player(
        player_id=rule.id,
        name=wording.name({m.role_class for m in chosen}),
        who=", ".join(m.short_name for m in chosen),
        member_ids=[m.entity_id for m in chosen],
        sees=wording.sees.format(hub=hub),
        actions=actions(wording),
        decision_t_hours=rule.decision_hours,
    )


def base_rate_policy(rule: PlayerRule, words: Wording, blend_lambda: float) -> PolicyTable:
    rows = [
        PolicyRow(
            bucket=r.bucket,
            probs=list(r.probs),
            rationale=words.rationales[r.bucket],
            precedent=words.precedent,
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


def player_policy_slot(
    player: Player, rule: PlayerRule, words: Wording, blend_lambda: float
) -> Slot:
    return Slot(
        slot_id=str(PolicySlot(player.player_id)),
        kind=SlotKind.PLAYER_POLICY,
        subject_id=player.player_id,
        label=words.policy.format(name=player.name.lower()),
        policy=base_rate_policy(rule, words, blend_lambda),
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
