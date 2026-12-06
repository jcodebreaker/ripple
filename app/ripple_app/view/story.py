import html

from ripple_app.view.texts import literal, template
from ripple_app.view.value_ids import token
from ripple_contracts.enums import Calendar, ResearchMode, ShockClass, SlotStatus, TimelineKind
from ripple_contracts.models import (
    ActionShare,
    Chapter,
    NodeSeries,
    Player,
    PlayerMove,
    ScenarioSpec,
    SnapshotMeta,
    TimelineEvent,
)
from ripple_contracts.refs import MAGNITUDE
from ripple_contracts.value_refs import FINAL, EffectValue, ShareValue, SlotValue
from ripple_engine.kernels.timing import FIRST_CLOSE_HOURS, grid_index

CLOCK_LABEL = "Monday's close"
CHECK_HOURS = 17.0
TOP_MARKET_EVENTS = 6
ASIA = frozenset({Calendar.JP, Calendar.KR, Calendar.TW})
CHAPTER_WINDOWS = (
    (0.0, 0.25, "The news"),
    (0.25, 2.5, "After hours"),
    (2.5, CHECK_HOURS, "Asia trades"),
    (CHECK_HOURS, FIRST_CLOSE_HOURS, "US opens"),
    (FIRST_CLOSE_HOURS, 71.5, "Days 2–3"),
    (71.5, 167.5, "Week 1"),
    (167.5, 720.01, "Weeks 2–4"),
)
NEWS: dict[str, str] = {
    ShockClass.KEY_PERSON_DEPARTURE: "{hub} announces its CEO is leaving",
    ShockClass.CUSTOMER_SPEND_CUT: "{hub} says it will cut data-centre spending by {cut}",
}


def _news(spec: ScenarioSpec, hub: str) -> str:
    news = NEWS.get(spec.shock.shock_class)
    if news is None:
        return literal(spec.shock.title)
    return news.format(hub=hub, cut=token(SlotValue(MAGNITUDE)))


def top_action(histogram: list[ActionShare]) -> ActionShare:
    return max(histogram, key=lambda a: a.share)


def moves(player: Player, histogram: list[ActionShare]) -> list[PlayerMove]:
    top = top_action(histogram)
    vid = token(ShareValue(player.player_id, top.action_id))
    return [
        PlayerMove(t_hours=CHECK_HOURS, text=template("Checking how exposed they are")),
        PlayerMove(
            t_hours=player.decision_t_hours, text=template(f"{literal(top.label)} in {vid} of runs")
        ),
    ]


def _hub_events(spec: ScenarioSpec, hub: NodeSeries) -> list[TimelineEvent]:
    name, eid = literal(hub.short_name), hub.entity_id
    late = token(EffectValue(eid, "p50", grid_index(spec, 0.25)))
    close = token(EffectValue(eid, "p50", grid_index(spec, FIRST_CLOSE_HOURS)))
    end = token(EffectValue(eid, "p50", FINAL))
    rows = (
        (0.0, TimelineKind.SHOCK, f"{_news(spec, name)}, just after the market closes."),
        (0.25, TimelineKind.MARKET, f"{name} trades at {late} after hours."),
        (17.0, TimelineKind.SIGNAL, "New York opens."),
        (FIRST_CLOSE_HOURS, TimelineKind.MARKET, f"{name} ends its first full session at {close}."),
        (spec.grid[-1].t_hours, TimelineKind.MARKET, f"After a month, {name} is at {end}."),
    )
    return [TimelineEvent(t_hours=t, kind=k, text=template(x), entity_id=eid) for t, k, x in rows]


def _asia_events(spec: ScenarioSpec) -> list[TimelineEvent]:
    calendars = {n.entity.calendar for n in spec.nodes if n.hop > 0}
    rows = []
    if calendars & {Calendar.JP, Calendar.KR}:
        rows.append((2.5, "Tokyo and Seoul open."))
    if Calendar.TW in calendars:
        rows.append((3.5, "Taipei opens."))
    return [TimelineEvent(t_hours=t, kind=TimelineKind.SIGNAL, text=template(x)) for t, x in rows]


def _reaction_events(nodes: list[NodeSeries]) -> list[TimelineEvent]:
    chosen = [n for n in nodes if n.hop > 0 and 0 < n.rank <= TOP_MARKET_EVENTS]
    return [
        TimelineEvent(
            t_hours=n.onset_hours,
            kind=TimelineKind.MARKET,
            text=template(f"{literal(n.short_name)} starts to react."),
            entity_id=n.entity_id,
        )
        for n in chosen
    ]


def _player_events(player: Player, histogram: list[ActionShare]) -> list[TimelineEvent]:
    top = top_action(histogram)
    vid = token(ShareValue(player.player_id, top.action_id))
    label = literal(f"{top.label[:1].lower()}{top.label[1:]}")
    name = literal(player.name)
    rows = (
        (CHECK_HOURS, f"{name} check how exposed they are."),
        (player.decision_t_hours, f"{name} decide: {label} in {vid} of runs."),
    )
    return [
        TimelineEvent(
            t_hours=t, kind=TimelineKind.AGENT, text=template(x), player_id=player.player_id
        )
        for t, x in rows
    ]


def timeline(
    spec: ScenarioSpec, nodes: list[NodeSeries], players: list[tuple[Player, list[ActionShare]]]
) -> list[TimelineEvent]:
    hub = next(n for n in nodes if n.hop == 0)
    events = _hub_events(spec, hub) + _asia_events(spec) + _reaction_events(nodes)
    for player, histogram in players:
        events.extend(_player_events(player, histogram))
    return sorted(events, key=lambda e: (e.t_hours, e.kind.value, e.entity_id or ""))


def safe(text: str) -> str:
    return html.escape(literal(text), quote=False)


def _verb(names: list[str]) -> str:
    return "reacts" if len(names) == 1 else "react"


def _chapter_texts(spec: ScenarioSpec, hub: NodeSeries, player: Player | None) -> list[str]:
    name, eid = safe(hub.short_name), hub.entity_id
    asian = sorted(
        safe(n.entity.short_name) for n in spec.nodes if n.hop == 1 and n.entity.calendar in ASIA
    )
    after = token(EffectValue(eid, "p50", grid_index(spec, 2.5)))
    close = token(EffectValue(eid, "p50", grid_index(spec, FIRST_CLOSE_HOURS)))
    end = token(EffectValue(eid, "p50", FINAL))
    asia = (
        f"<b>Asian suppliers trade first.</b> {', '.join(asian)} {_verb(asian)} at home."
        if asian
        else "<b>Asia trades.</b> No closely linked Asian names, so the move waits for New York."
    )
    decide = (
        f"<b>{safe(player.name)} decide.</b> Their response adds a second, smaller shock."
        if player is not None
        else "<b>The first week.</b> Prices settle as the news is absorbed."
    )
    return [
        f"<b>{_news(spec, name)}.</b> The market has just closed, so the first reaction "
        "comes in after-hours trading.",
        f"<b>{name} moves in late trading.</b> By the end of the session it is at {after}.",
        asia,
        f"<b>New York opens.</b> {name} ends its first full session at {close}.",
        "<b>The move spreads.</b> Names further from the shock start to drift.",
        decide,
        f"<b>The drift plays out.</b> After a month, {name} is at {end}.",
    ]


def chapters(spec: ScenarioSpec, nodes: list[NodeSeries], player: Player | None) -> list[Chapter]:
    hub = next(n for n in nodes if n.hop == 0)
    texts = _chapter_texts(spec, hub, player)
    return [
        Chapter(a_hours=a, b_hours=b, tag=tag, text=template(text))
        for (a, b, tag), text in zip(CHAPTER_WINDOWS, texts, strict=True)
    ]


def meta(spec: ScenarioSpec, flags: list[str]) -> SnapshotMeta:
    sources = {e for s in spec.slots for e in s.evidence_ids}
    return SnapshotMeta(
        title=spec.shock.title,
        category=spec.shock.category,
        horizon_days=spec.shock.horizon_days,
        clock_label=CLOCK_LABEL,
        n_sources=len(sources),
        research_mode=ResearchMode.OFFLINE,
        unfilled_slot_ids=sorted(s.slot_id for s in spec.slots if s.status == SlotStatus.UNFILLED),
        flags=flags,
    )
