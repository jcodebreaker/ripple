from ripple_contracts.enums import ResearchMode, SeverityBucket, SlotStatus, TimelineKind
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import (
    ActionShare,
    Chapter,
    Player,
    PlayerMove,
    PlayerResult,
    PolicyTable,
    Scenario,
    ScenarioSpec,
    SnapshotMeta,
    TextTemplate,
    TimelineEvent,
)
from ripple_contracts.value_refs import ShareValue
from ripple_testing.fake_numbers import NodeFinal
from ripple_testing.fake_players import policy_slot_id
from ripple_testing.fake_series import rounded

SCENARIO_MULTIPLIERS = (1.0, 1.25, 1.4)
CHAPTERS = (
    (0.0, 0.25, "The news"),
    (0.25, 2.5, "After hours"),
    (2.5, 17.0, "Asia trades"),
    (17.0, 23.5, "US opens"),
    (23.5, 71.5, "Days 2–3"),
    (71.5, 167.5, "Week 1"),
    (167.5, 720.0, "Weeks 2–4"),
)
FEW_ANALOGUES = 3


def _policy(spec: ScenarioSpec) -> PolicyTable:
    slot = next(s for s in spec.slots if s.slot_id == policy_slot_id())
    if slot.policy is None:
        raise ValidationFailed("policy slot has no policy table")
    return slot.policy


def _player_result(spec: ScenarioSpec, player: Player) -> PlayerResult:
    policy = _policy(spec)
    row = next(r for r in policy.rows if r.bucket == SeverityBucket.MODERATE)
    histogram = [
        ActionShare(action_id=a.action_id, label=a.label, share=p)
        for a, p in zip(player.actions, row.probs, strict=True)
    ]
    top = max(histogram, key=lambda h: h.share)
    vid = str(ShareValue(player.player_id, top.action_id))
    moves = [
        PlayerMove(t_hours=17.0, text=TextTemplate(text="Checking how exposed they are")),
        PlayerMove(
            t_hours=player.decision_t_hours,
            text=TextTemplate(text=f"{top.label} in {{{{{vid}}}}} of runs", refs=[vid]),
        ),
    ]
    return PlayerResult(player=player, policy=policy, histogram=histogram, moves=moves)


def _scenarios(result: PlayerResult, finals: list[NodeFinal], hub_id: str) -> list[Scenario]:
    out = []
    for share, mult in zip(result.histogram, SCENARIO_MULTIPLIERS, strict=True):
        medians = {f.node.entity.entity_id: rounded(f.final * mult) for f in finals}
        out.append(
            Scenario(
                scenario_id=share.action_id,
                label=f"{result.player.name}: {share.label.lower()}",
                action_id=share.action_id,
                probability=share.share,
                hub_p50_final=medians[hub_id],
                node_p50_final=medians,
            )
        )
    return out


def players_and_scenarios(
    spec: ScenarioSpec, finals: list[NodeFinal]
) -> tuple[list[PlayerResult], list[Scenario]]:
    results = [_player_result(spec, p) for p in spec.players]
    scenarios = [s for r in results for s in _scenarios(r, finals, spec.shock.target_id)]
    return results, scenarios


def timeline(spec: ScenarioSpec) -> list[TimelineEvent]:
    hub = next(n for n in spec.nodes if n.hop == 0)
    events = [
        TimelineEvent(
            t_hours=0.0,
            kind=TimelineKind.SHOCK,
            text=TextTemplate(text=f"The shock hits {hub.entity.short_name}."),
            entity_id=hub.entity.entity_id,
        )
    ]
    events.extend(
        TimelineEvent(
            t_hours=n.onset_hours,
            kind=TimelineKind.MARKET,
            text=TextTemplate(text=f"{n.entity.short_name} starts to react."),
            entity_id=n.entity.entity_id,
        )
        for n in spec.nodes
        if n.hop == 1
    )
    events.extend(
        TimelineEvent(
            t_hours=p.decision_t_hours,
            kind=TimelineKind.AGENT,
            text=TextTemplate(text=f"{p.name} decide."),
            player_id=p.player_id,
        )
        for p in spec.players
    )
    return sorted(events, key=lambda e: (e.t_hours, e.entity_id or "", e.player_id or ""))


def chapters(spec: ScenarioSpec) -> list[Chapter]:
    hub = spec.shock.target_id
    return [
        Chapter(a_hours=a, b_hours=b, tag=tag, text=TextTemplate(text=f"<b>{tag}</b> for {hub}."))
        for a, b, tag in CHAPTERS
    ]


def meta(spec: ScenarioSpec) -> SnapshotMeta:
    sources = {e for s in spec.slots for e in s.evidence_ids}
    return SnapshotMeta(
        title=spec.shock.title,
        category=spec.shock.category,
        horizon_days=spec.shock.horizon_days,
        clock_label="Monday's close",
        n_sources=len(sources),
        research_mode=ResearchMode.OFFLINE,
        unfilled_slot_ids=[s.slot_id for s in spec.slots if s.status == SlotStatus.UNFILLED],
        flags=["few_analogues"] if len(spec.events) < FEW_ANALOGUES else [],
    )
