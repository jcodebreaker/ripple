from ripple_app.view.story import moves
from ripple_contracts.models import ActionShare, Player, PlayerResult, Scenario, ScenarioSpec
from ripple_contracts.results import PlayerOutcome
from ripple_engine.ids import policy_slot


def histogram(player: Player, outcome: PlayerOutcome) -> list[ActionShare]:
    labels: dict[str, str] = {a.action_id: a.label for a in player.actions}
    return [
        ActionShare(action_id=a, label=labels[a], share=share)
        for a, share in outcome.shares.items()
    ]


def scenario_label(player: Player, action_id: str) -> str:
    label = next(a.label for a in player.actions if a.action_id == action_id)
    return f"{player.name}: {label[:1].lower()}{label[1:]}"


def scenarios(player: Player, outcome: PlayerOutcome, hub_id: str) -> list[Scenario]:
    return [
        Scenario(
            scenario_id=group.action_id,
            label=scenario_label(player, group.action_id),
            action_id=group.action_id,
            probability=group.probability,
            hub_p50_final=group.node_p50_final[hub_id],
            node_p50_final=group.node_p50_final,
        )
        for group in outcome.groups
    ]


def player_results(
    spec: ScenarioSpec, outcome: PlayerOutcome | None
) -> tuple[list[PlayerResult], list[Scenario]]:
    if outcome is None:
        return [], []
    player = next(p for p in spec.players if p.player_id == outcome.player_id)
    table = next(s.policy for s in spec.slots if s.slot_id == policy_slot(player.player_id))
    if table is None:
        return [], []
    shares = histogram(player, outcome)
    found = PlayerResult(player=player, policy=table, histogram=shares, moves=moves(player, shares))
    return [found], scenarios(player, outcome, spec.shock.target_id)
