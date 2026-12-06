from ripple_contracts.enums import SlotKind
from ripple_contracts.models import ActionDef, Player, PolicyTable, ScenarioSpec, Slot
from ripple_contracts.refs import EdgeSlot, ThemeSlot, parse_slot_ref
from ripple_engine import InvalidSpecError, PlayerWording, TemplateWording, Wording

SHOCK_KINDS = (SlotKind.PRICED_IN, SlotKind.SHOCK_MAGNITUDE, SlotKind.ANALOGUE_SET)


def _template(spec: ScenarioSpec, words: Wording) -> TemplateWording:
    template_id = spec.registry.template.id
    if template_id not in words.templates:
        raise InvalidSpecError(f"the viewer has no wording for template {template_id}")
    return words.templates[template_id]


def _player(spec: ScenarioSpec, player: Player, wording: PlayerWording) -> Player:
    nodes = {n.entity.entity_id: n.entity for n in spec.nodes}
    members = [nodes[m] for m in player.member_ids]
    hub = nodes[spec.shock.target_id].short_name if spec.shock.target_id in nodes else None
    actions = [
        ActionDef(
            action_id=a.action_id,
            label=a.label or w.label,
            description=a.description or w.description,
        )
        for a, w in zip(player.actions, wording.actions, strict=True)
    ]
    return player.model_copy(
        update={
            "name": player.name or wording.name({m.role_class for m in members}),
            "who": player.who or ", ".join(m.short_name for m in members),
            "sees": player.sees or wording.sees.format(hub=hub or "the company"),
            "actions": actions,
        }
    )


def _policy(table: PolicyTable, words: Wording) -> PolicyTable:
    rows = [
        r.model_copy(
            update={
                "rationale": r.rationale or words.rationales[r.bucket],
                "precedent": r.precedent or words.precedent,
            }
        )
        for r in table.rows
    ]
    return table.model_copy(update={"rows": rows})


def _names(spec: ScenarioSpec) -> dict[str, str]:
    return {n.entity.entity_id: n.entity.short_name for n in spec.nodes}


def _edge_text(ref: EdgeSlot, words: Wording) -> str:
    match ref.field:
        case "exposure":
            return words.exposure[ref.edge.type]
        case "exists":
            return words.exists
        case "sign":
            return words.sign
        case "reach":
            return words.reach
        case "gain":
            return words.gain


def _edge_label(spec: ScenarioSpec, ref: EdgeSlot, words: Wording) -> str:
    names = _names(spec)
    edge = ref.edge
    return _edge_text(ref, words).format(src=names[edge.src_id], dst=names[edge.dst_id])


def _shock_label(spec: ScenarioSpec, kind: SlotKind, words: Wording) -> str:
    template = _template(spec, words)
    if kind == SlotKind.PRICED_IN:
        return words.priced_in
    if kind == SlotKind.ANALOGUE_SET:
        return template.analogues
    size = template.magnitude or ""
    return size if spec.shock.magnitude is not None else words.assumed.format(label=size)


def _label(spec: ScenarioSpec, slot: Slot, players: dict[str, Player], words: Wording) -> str:
    ref = parse_slot_ref(slot.slot_id)
    if isinstance(ref, EdgeSlot):
        return _edge_label(spec, ref, words)
    if isinstance(ref, ThemeSlot):
        return words.theme_gain.format(hub=_names(spec).get(spec.shock.target_id, "the company"))
    if slot.kind in SHOCK_KINDS:
        return _shock_label(spec, slot.kind, words)
    player = players.get(slot.subject_id)
    return words.policy.format(name=player.name.lower()) if player is not None else ""


def _slot(spec: ScenarioSpec, slot: Slot, players: dict[str, Player], words: Wording) -> Slot:
    update: dict[str, object] = {}
    if not slot.label:
        update["label"] = _label(spec, slot, players, words)
    if slot.policy is not None:
        update["policy"] = _policy(slot.policy, words)
    return slot.model_copy(update=update) if update else slot


def label_spec(spec: ScenarioSpec, words: Wording) -> ScenarioSpec:
    wording = _template(spec, words).player
    players = (
        [_player(spec, p, wording) for p in spec.players] if wording is not None else spec.players
    )
    by_id = {p.player_id: p for p in players}
    slots = [_slot(spec, s, by_id, words) for s in spec.slots]
    return spec.model_copy(update={"slots": slots, "players": players})
