from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from ripple_contracts.enums import EdgeType, GraphOp, ReviewStatus, SlotKind
from ripple_contracts.models import Edge, Entity, FilingMeta
from ripple_contracts.profile import ProfileFact
from ripple_contracts.refs import EdgeId
from ripple_research.profile.agreements import Agreement
from ripple_research.profile.facts import Source
from ripple_research.profile.reconcile import (
    Action,
    Signal,
    agreed,
    closed,
    confirmed,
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
AGREEMENT_ENDED = "a current report states the agreement ended"
REOPENED = "the link was closed or verified by a person before, so reopening it waits for review"
CUSTOMER_KEY = "customer"
AGREEMENT_KEY = "agreement:"


@dataclass
class Relinked:
    changed: list[str] = field(default_factory=list)
    queued: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Scope:
    key: str = CUSTOMER_KEY
    restated: frozenset[str] | None = None


def _customer_facts(facts: Sequence[ProfileFact], key: str = CUSTOMER_KEY) -> list[ProfileFact]:
    return [
        f
        for f in facts
        if f.kind == SlotKind.PROFILE_COUNTERPARTY
        and f.key == key
        and f.object_entity_id is not None
    ]


def _ending_edge(owner_id: str, ending: Ending) -> EdgeId:
    kind = EdgeType.SUPPLIER if ending.relation == "customer" else EdgeType.CUSTOMER
    return EdgeId(ending.entity_id, owner_id, kind)


def _current(services: ProfileServices, edge: EdgeId) -> Edge | None:
    return current_edge(services.kb, str(edge), edge.src_id, edge.dst_id)


def _reopens(services: ProfileServices, edge_ids: Sequence[str]) -> bool:
    for edge_id in edge_ids:
        history = services.kb.edge_history(edge_id)
        latest = max(history, key=lambda e: e.recorded_at, default=None)
        if latest is not None and (
            latest.valid_to is not None or latest.review_status == ReviewStatus.HUMAN_VERIFIED
        ):
            return True
    return False


def _created(
    services: ProfileServices, action: Action | None, edge_ids: Sequence[str]
) -> Action | None:
    if action is None or action.op != GraphOp.CREATED or not _reopens(services, edge_ids):
        return action
    return replace(action, review=REOPENED)


def _fact_actions(
    services: ProfileServices,
    owner: Entity,
    facts: Sequence[ProfileFact],
    source: Source,
    amendment: bool,
) -> list[Action]:
    actions: list[Action] = []
    for fact in facts:
        customer = fact.object_entity_id or ""
        edge_id = customer_edge_id(owner.entity_id, customer)
        current = current_edge(services.kb, edge_id, customer, owner.entity_id)
        signal = Signal(fact, source.valid_from, amendment, owner.calendar)
        action = _created(services, reconcile_fact(signal, current, services.now()), [edge_id])
        if action is not None:
            actions.append(action)
    return actions


def _closing(
    services: ProfileServices, edges: Sequence[EdgeId], source: Source, why: str | None
) -> list[Action]:
    actions: list[Action] = []
    for edge in edges:
        current = _current(services, edge)
        action = (
            None
            if current is None
            else closed(current, source.valid_from, source.trigger, services.now())
        )
        if action is not None:
            actions.append(action if why is None else replace(action, review=why))
    return actions


def _ending_actions(
    services: ProfileServices, owner: Entity, found: Sequence[Ending], source: Source
) -> list[Action]:
    actions: list[Action] = []
    for ending in found:
        why = SUBSIDIARY_ENDING if ending.via_subsidiary else None
        actions += _closing(services, [_ending_edge(owner.entity_id, ending)], source, why)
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


def _settle(services: ProfileServices, actions: Sequence[Action], trigger: str) -> Relinked:
    result = Relinked()
    for action in one_per_edge(actions):
        reason = review_reason(action)
        if reason is None:
            result.changed.append(apply_action(services, action, trigger).edge_id)
        else:
            result.queued.append(queue_review(services, action, trigger, reason))
    return result


def relink(
    services: ProfileServices,
    owner: Entity,
    found: Sequence[Ending],
    source: Source,
    meta: FilingMeta | None,
    scope: Scope | None = None,
) -> Relinked:
    scope = scope or Scope()
    amendment = meta is not None and meta.form_type.upper().endswith("/A")
    current = [
        f
        for f in _customer_facts(services.store.facts(owner.entity_id), scope.key)
        if f.period == source.period and (scope.restated is None or f.fact_id in scope.restated)
    ]
    actions = _ending_actions(services, owner, found, source)
    if scope.key == CUSTOMER_KEY and scope.restated is None:
        actions += _dropped_actions(services, owner)
    actions += _fact_actions(services, owner, current, source, amendment)
    return _settle(services, actions, source.trigger)


def perspectives(owner_id: str, party_id: str, relation: str | None) -> list[EdgeId]:
    sells = [
        EdgeId(party_id, owner_id, EdgeType.SUPPLIER),
        EdgeId(owner_id, party_id, EdgeType.CUSTOMER),
    ]
    buys = [
        EdgeId(party_id, owner_id, EdgeType.CUSTOMER),
        EdgeId(owner_id, party_id, EdgeType.SUPPLIER),
    ]
    if relation == "customer":
        return sells
    if relation == "supplier":
        return buys
    return [*sells, *buys]


def _agreement_action(
    services: ProfileServices, owner: Entity, fact: ProfileFact, source: Source
) -> Action | None:
    relation = fact.key.removeprefix(AGREEMENT_KEY)
    edges = perspectives(owner.entity_id, fact.object_entity_id or "", relation)
    signal = Signal(fact, source.valid_from, False, owner.calendar)
    for edge in edges:
        current = _current(services, edge)
        if current is not None:
            return confirmed(signal, current, services.now())
    return _created(services, agreed(signal, edges[0], services.now()), [str(e) for e in edges])


def relink_agreements(
    services: ProfileServices,
    owner: Entity,
    entered: Sequence[ProfileFact],
    ended: Sequence[Agreement],
    found: Sequence[Ending],
    source: Source,
) -> Relinked:
    actions = _ending_actions(services, owner, found, source)
    for agreement in ended:
        why = SUBSIDIARY_ENDING if agreement.via_subsidiary else AGREEMENT_ENDED
        edges = perspectives(owner.entity_id, agreement.entity_id, None)
        actions += _closing(services, edges, source, why)
    for fact in entered:
        action = _agreement_action(services, owner, fact, source)
        if action is not None:
            actions.append(action)
    return _settle(services, actions, source.trigger)
