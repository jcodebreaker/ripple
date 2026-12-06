from dataclasses import dataclass

import numpy as np

from ripple_contracts.models import Player, PolicyTable, ScenarioSpec, Slot
from ripple_contracts.refs import PolicySlot
from ripple_contracts.registry import Lift, PlayerRule, RivalBonus
from ripple_engine.arrays import BoolArray, FloatArray, IntArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.layout import Layout
from ripple_engine.params.players import ACTION_IDS, policy_matrix

MODERATE_FROM = 1.0
SEVERE_ABOVE = 2.0
HOLD, TRIM, COUNTER = range(3)


@dataclass(frozen=True)
class PlayerConfig:
    player: Player
    table: PolicyTable
    policy: FloatArray
    impulse_edges: BoolArray
    bonus_edges: BoolArray
    propagate_edges: BoolArray
    rule: PlayerRule


def _table(slots: dict[str, Slot], player: Player) -> PolicyTable:
    slot = slots.get(str(PolicySlot(player.player_id)))
    if slot is None or slot.policy is None:
        raise InvalidSpecError(f"player {player.player_id} has no policy slot")
    return slot.policy


def check_members(player: Player, layout: Layout) -> None:
    members = player.member_ids
    problems = []
    if not members:
        problems.append("no members")
    if len(set(members)) != len(members):
        problems.append("duplicate members")
    if layout.node_ids[layout.hub] in members:
        problems.append("the shocked company as a member")
    outside = sorted(set(members) - set(layout.node_ids))
    if outside:
        problems.append(f"members outside the spec: {', '.join(outside)}")
    if problems:
        raise InvalidSpecError(f"player {player.player_id} has {'; '.join(problems)}")


def _bonus_edges(layout: Layout, rule: PlayerRule) -> BoolArray:
    match rule.counter:
        case Lift():
            return np.zeros(len(layout.edges), dtype=np.bool_)
        case RivalBonus(through=through):
            return np.asarray(layout.of_kinds(through) & layout.from_hub(), dtype=np.bool_)


def player_config(
    spec: ScenarioSpec, layout: Layout, slots: dict[str, Slot], rule: PlayerRule | None
) -> PlayerConfig | None:
    if not spec.players:
        return None
    player = spec.players[0]
    if rule is None or rule.id != player.player_id:
        raise InvalidSpecError(f"the template has no rule for player {player.player_id}")
    check_members(player, layout)
    table = _table(slots, player)
    chosen = np.array([k in set(player.member_ids) for k in layout.node_ids], dtype=np.bool_)
    from_members = chosen[layout.src] & layout.of_kinds(rule.buys_through)
    impulse = from_members & (layout.dst == layout.hub) if rule.into_origin else from_members
    return PlayerConfig(
        player=player,
        table=table,
        policy=policy_matrix(table, rule),
        impulse_edges=np.asarray(impulse, dtype=np.bool_),
        bonus_edges=_bonus_edges(layout, rule),
        propagate_edges=layout.avoiding(chosen),
        rule=rule,
    )


def buckets(severity: FloatArray) -> IntArray:
    moderate = (severity >= MODERATE_FROM).astype(np.int64)
    return moderate + (severity > SEVERE_ABOVE).astype(np.int64)


def choose(policy: FloatArray, bucket: IntArray, u: FloatArray, active: BoolArray) -> IntArray:
    cumulative = np.cumsum(policy[bucket], axis=1)
    action = (u >= cumulative[:, 0]).astype(np.int64) + (u >= cumulative[:, 1]).astype(np.int64)
    return np.where(active, np.minimum(action, COUNTER), HOLD)


def one_hot(action: IntArray) -> FloatArray:
    return np.eye(len(ACTION_IDS))[action]


def expected(policy: FloatArray, bucket: IntArray, active: BoolArray) -> FloatArray:
    hold = np.zeros((bucket.size, len(ACTION_IDS)))
    hold[:, HOLD] = 1.0
    return np.where(active[:, None], policy[bucket], hold)


@dataclass(frozen=True)
class Sizing:
    base: FloatArray
    exposure: FloatArray
    cut: FloatArray
    raise_by: FloatArray


def lift(config: PlayerConfig, layout: Layout, sizing: Sizing) -> FloatArray:
    gain = np.where(config.impulse_edges[None, :], sizing.base * sizing.raise_by[:, None], 0.0)
    return np.asarray(gain @ layout.scatter, dtype=np.float64)


def rival_bonus(
    config: PlayerConfig, layout: Layout, sizing: Sizing, trim: FloatArray
) -> FloatArray:
    share = np.where(config.impulse_edges[None, :], sizing.exposure, 0.0).sum(axis=1)
    cut = sizing.cut
    bonus = np.where(config.bonus_edges[None, :], sizing.base * (cut * share)[:, None], 0.0)
    return np.asarray(trim + bonus @ layout.scatter, dtype=np.float64)


def counter_impulse(
    config: PlayerConfig, layout: Layout, sizing: Sizing, trim: FloatArray
) -> FloatArray:
    match config.rule.counter:
        case Lift():
            return lift(config, layout, sizing)
        case RivalBonus():
            return rival_bonus(config, layout, sizing, trim)


def impulses(
    config: PlayerConfig,
    layout: Layout,
    base: FloatArray,
    exposure: FloatArray,
    sizes: tuple[FloatArray, FloatArray],
) -> tuple[FloatArray, FloatArray]:
    cut, raise_by = sizes
    loss = np.where(config.impulse_edges[None, :], -base * cut[:, None], 0.0)
    trim = loss @ layout.scatter
    sizing = Sizing(base=base, exposure=exposure, cut=cut, raise_by=raise_by)
    return trim, counter_impulse(config, layout, sizing, trim)


def first_impulse(weights: FloatArray, trim: FloatArray, counter: FloatArray) -> FloatArray:
    return weights[:, TRIM, None] * trim + weights[:, COUNTER, None] * counter
