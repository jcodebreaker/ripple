from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from ripple_contracts.enums import EdgeType, SlotKind
from ripple_contracts.models import Entity, FilingMeta
from ripple_contracts.profile import ProfileFact
from ripple_contracts.refs import EdgeId
from ripple_research.profile.facts import Source
from ripple_research.profile.reconcile import (
    Action,
    Signal,
    closed,
    customer_edge_id,
    dropped,
    reconcile_fact,
    weakened,
)
from ripple_research.profile.templates import Ending
from ripple_research.profile.write import (
    ProfileServices,
    apply_action,
    current_edge,
    queue_review,
    review_reason,
)

SUBSIDIARY_ENDING = "the ending names a subsidiary, so the parent's link stays open"


@dataclass
class Relinked:
    changed: list[str] = field(default_factory=list)
    queued: list[str] = field(default_factory=list)


def _customer_facts(facts: Sequence[ProfileFact]) -> list[ProfileFact]:
    return [
        f
        for f in facts
        if f.kind == SlotKind.PROFILE_COUNTERPARTY
        and f.key == "customer"
        and f.object_entity_id is not None
    ]


def _ending_edge(owner_id: str, ending: Ending) -> EdgeId:
    kind = EdgeType.SUPPLIER if ending.relation == "customer" else EdgeType.CUSTOMER
    return EdgeId(ending.entity_id, owner_id, kind)


def _fact_actions(
    services: ProfileServices,
    owner: Entity,
    facts: Sequence[ProfileFact],
    source: Source,
    amendment: bool,
) -> list[Action]:
    actions: list[Action] = []
    for fact in _customer_facts(facts):
        customer = fact.object_entity_id or ""
        current = current_edge(
            services.kb, customer_edge_id(owner.entity_id, customer), customer, owner.entity_id
        )
        signal = Signal(fact, source.valid_from, amendment, owner.calendar)
        action = reconcile_fact(signal, current, services.now())
        if action is not None:
            actions.append(action)
    return actions


def _ending_actions(
    services: ProfileServices, owner: Entity, found: Sequence[Ending], source: Source
) -> list[Action]:
    actions: list[Action] = []
    for ending in found:
        edge = _ending_edge(owner.entity_id, ending)
        current = current_edge(services.kb, str(edge), edge.src_id, edge.dst_id)
        action = (
            None
            if current is None
            else closed(current, source.valid_from, source.trigger, services.now())
        )
        if action is not None and ending.via_subsidiary:
            action = replace(action, review=SUBSIDIARY_ENDING)
        if action is not None:
            actions.append(action)
    return actions


def _dropped_actions(services: ProfileServices, owner: Entity) -> list[Action]:
    history = [
        version
        for fact in _customer_facts(services.store.facts(owner.entity_id))
        for version in services.store.fact_history(fact.fact_id)
    ]
    actions: list[Action] = []
    for customer, since in dropped(history).items():
        current = current_edge(
            services.kb, customer_edge_id(owner.entity_id, customer), customer, owner.entity_id
        )
        action = None if current is None else weakened(current, since, services.now())
        if action is not None:
            actions.append(action)
    return actions


def one_per_edge(actions: Sequence[Action]) -> list[Action]:
    kept: dict[str, Action] = {}
    for action in actions:
        kept.setdefault(action.edge.edge_id, action)
    return list(kept.values())


def relink(
    services: ProfileServices,
    owner: Entity,
    found: Sequence[Ending],
    source: Source,
    meta: FilingMeta | None,
) -> Relinked:
    amendment = meta is not None and meta.form_type.upper().endswith("/A")
    current = [f for f in services.store.facts(owner.entity_id) if f.period == source.period]
    actions = _ending_actions(services, owner, found, source)
    actions += _dropped_actions(services, owner)
    actions += _fact_actions(services, owner, current, source, amendment)
    result = Relinked()
    for action in one_per_edge(actions):
        reason = review_reason(action)
        if reason is None:
            result.changed.append(apply_action(services, action, source.trigger).edge_id)
        else:
            result.queued.append(queue_review(services, action, source.trigger, reason))
    return result
