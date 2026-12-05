import numpy as np

from ripple_contracts.models import ActionShare, Player, Scenario
from ripple_engine.arrays import FloatArray, IntArray
from ripple_engine.players import ACTION_IDS
from ripple_engine.quantiles import round_one


def histogram(player: Player, action: IntArray) -> list[ActionShare]:
    counts = np.bincount(action, minlength=len(ACTION_IDS))
    labels = {a.action_id: a.label for a in player.actions}
    return [
        ActionShare(action_id=a, label=labels[a], share=round_one(counts[i] / action.size))
        for i, a in enumerate(ACTION_IDS)
    ]


def scenario_label(player: Player, action_id: str) -> str:
    label = next(a.label for a in player.actions if a.action_id == action_id)
    return f"{player.name}: {label[:1].lower()}{label[1:]}"


def scenarios(
    player: Player, action: IntArray, final: FloatArray, node_ids: tuple[str, ...], hub: int
) -> list[Scenario]:
    out = []
    for i, action_id in enumerate(ACTION_IDS):
        chosen = action == i
        if not chosen.any():
            continue
        medians = np.median(final[chosen], axis=0)
        out.append(
            Scenario(
                scenario_id=action_id,
                label=scenario_label(player, action_id),
                action_id=action_id,
                probability=round_one(float(chosen.mean())),
                hub_p50_final=round_one(float(medians[hub])),
                node_p50_final={
                    k: round_one(float(v)) for k, v in zip(node_ids, medians, strict=True)
                },
            )
        )
    return out
