import numpy as np

from ripple_contracts.models import Player
from ripple_contracts.results import ActionGroup, PlayerOutcome
from ripple_engine.arrays import FloatArray, IntArray
from ripple_engine.params.players import ACTION_IDS
from ripple_engine.simulate.quantiles import round_one


def shares(action: IntArray) -> tuple[tuple[str, float], ...]:
    counts = np.bincount(action, minlength=len(ACTION_IDS))
    return tuple((a, round_one(counts[i] / action.size)) for i, a in enumerate(ACTION_IDS))


def groups(action: IntArray, final: FloatArray, node_ids: tuple[str, ...]) -> list[ActionGroup]:
    out = []
    for i, action_id in enumerate(ACTION_IDS):
        chosen = action == i
        if not chosen.any():
            continue
        medians = np.median(final[chosen], axis=0)
        out.append(
            ActionGroup(
                action_id=action_id,
                probability=round_one(float(chosen.mean())),
                node_p50_final=tuple(
                    (k, round_one(float(v))) for k, v in zip(node_ids, medians, strict=True)
                ),
            )
        )
    return out


def player_outcome(
    player: Player, action: IntArray, final: FloatArray, node_ids: tuple[str, ...]
) -> PlayerOutcome:
    return PlayerOutcome(
        player_id=player.player_id,
        shares=shares(action),
        groups=groups(action, final, node_ids),
    )
