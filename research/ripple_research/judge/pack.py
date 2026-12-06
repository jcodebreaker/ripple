from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol

from ripple_contracts.enums import PackMode, VerifierResult
from ripple_contracts.errors import ExternalSourceError, NotFoundError, ValidationFailed
from ripple_contracts.judgement import (
    J_MAP_VERSION,
    SCHEMA_VERSION,
    BaselineSign,
    JudgePack,
    PackEdge,
    PackEvidence,
    ShockPassage,
    SignRule,
    size_label,
)
from ripple_contracts.models import (
    AcceptedFiling,
    Document,
    Edge,
    Entity,
    Evidence,
    ModelParam,
    ScenarioSpec,
    Subgraph,
)
from ripple_contracts.refs import EDGE_FIELDS, EdgeSlot
from ripple_contracts.registry import SectorChannel
from ripple_research.judge.passages import (
    MAX_DOC_CHARS,
    MAX_DOCS,
    direction_text,
    document_paragraphs,
    earnings_text,
    hypothetical_texts,
    numbered,
    passage_id,
)
from ripple_research.judge.tickets import Ticket
from ripple_research.verify.sessions import NEW_YORK, closing_time, is_session

MAX_EVIDENCE_PER_LINK = 3
HUB_DAY_FORMS = ("8-K", "6-K", "10-Q", "10-K", "20-F")
VERIFIED = frozenset({VerifierResult.EXACT, VerifierResult.PARTIAL})


class EvidenceReader(Protocol):
    def evidence(self, evidence_ids: list[str]) -> list[Evidence]: ...


class HubDayGraph(EvidenceReader, Protocol):
    def get_entity(self, entity_id: str) -> Entity: ...
    def list_entities(self) -> list[Entity]: ...
    def neighbourhood(self, entity_id: str, hops: int, as_of: date | None = None) -> Subgraph: ...
    def add_document(self, document: Document, text: str) -> Document: ...


class HubDayFilings(Protocol):
    async def filings_between(
        self, ciks: list[str], start: datetime, end: datetime, forms: list[str]
    ) -> list[AcceptedFiling]: ...
    async def fetch(self, url: str) -> tuple[Document, str]: ...


@dataclass(frozen=True)
class JudgeInput:
    pack: JudgePack
    names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def informed(self) -> bool:
        if self.pack.mode is PackMode.HYPOTHETICAL:
            return True
        return any(p.doc_id is not None for p in self.pack.passages)


def entity_names(entity: Entity) -> tuple[str, ...]:
    found = [entity.name, entity.short_name, *entity.aliases]
    return tuple(dict.fromkeys(n for n in found if n))


def first_hop(edges: Iterable[Edge], hub_id: str) -> list[Edge]:
    unique = {e.edge_id: e for e in edges if e.src_id == hub_id}
    return [unique[k] for k in sorted(unique)]


def _readable(reader: EvidenceReader, ids: Iterable[str]) -> list[Evidence]:
    found: list[Evidence] = []
    for evidence_id in sorted(set(ids)):
        try:
            found.extend(reader.evidence([evidence_id]))
        except NotFoundError:
            continue
    return found


def _admissible(item: Evidence, as_of: date, strict: bool) -> bool:
    published = item.document.published_at
    if item.claim.verifier_result not in VERIFIED:
        return False
    if published is None:
        return not strict
    return published < as_of if strict else published <= as_of


def link_evidence(
    reader: EvidenceReader, ids: Iterable[str], as_of: date, strict: bool
) -> list[PackEvidence]:
    kept = [e for e in _readable(reader, ids) if _admissible(e, as_of, strict)]
    kept.sort(key=lambda e: (-e.score, e.evidence_id))
    return [
        PackEvidence(
            evidence_id=e.evidence_id,
            quote=e.claim.quote,
            tier=e.document.tier,
            published_at=e.document.published_at,
            has_value=e.claim.value is not None,
        )
        for e in kept[:MAX_EVIDENCE_PER_LINK]
    ]


def sign_rule(rules: Mapping[str, SignRule], edge: Edge) -> SignRule:
    rule = rules.get(edge.type)
    if rule is None:
        raise ValidationFailed(f"no sign rule for link kind {edge.type}")
    return rule


def pack_edge(
    edge: Edge, src: Entity, dst: Entity, rule: SignRule, evidence: list[PackEvidence]
) -> PackEdge:
    return PackEdge(
        edge_id=edge.edge_id,
        src_id=edge.src_id,
        dst_id=edge.dst_id,
        src_name=src.name,
        dst_name=dst.name,
        type=edge.type,
        sign_rule=rule,
        exposure_basis=edge.exposure_basis,
        size_label=size_label(edge.exposure_basis, edge.exposure_mean),
        dst_role=dst.role,
        dst_calendar=dst.calendar,
        evidence=evidence,
    )


def _edge_slot_evidence(spec: ScenarioSpec, edge: Edge) -> set[str]:
    by_id = {s.slot_id: s for s in spec.slots}
    ids = set(edge.evidence_ids)
    for name in EDGE_FIELDS:
        slot = by_id.get(str(EdgeSlot(edge.ref, name)))
        if slot is not None:
            ids.update(slot.evidence_ids)
    return ids


def _param_centre(param: ModelParam) -> float:
    values = param.dist.params.model_dump()
    centre = values.get("mu", values.get("value", values.get("median", 0.0)))
    return float(centre) if isinstance(centre, int | float) else 0.0


def phi_sign(params: Sequence[ModelParam], hub_id: str) -> BaselineSign:
    found = next((p for p in params if p.name == f"phi_theme:{hub_id}"), None)
    return -1 if found is not None and _param_centre(found) < 0.0 else 1


def spec_baseline_sign(spec: ScenarioSpec) -> BaselineSign:
    follows = any(
        isinstance(c, SectorChannel) and c.rule.rule == "follow_hub"
        for c in spec.registry.template.channels
    )
    return phi_sign(spec.params, spec.shock.target_id) if follows else 1


def spec_sign_rules(spec: ScenarioSpec) -> dict[str, SignRule]:
    return {k.id: k.sign for k in spec.registry.link_kinds}


def hypothetical_input(
    spec: ScenarioSpec, reader: EvidenceReader, run_day: date | None = None
) -> JudgeInput:
    shock = spec.shock
    strict = run_day is not None and shock.as_of < run_day
    entities = {n.entity.entity_id: n.entity for n in spec.nodes}
    hub = entities[shock.target_id]
    rules = spec_sign_rules(spec)
    edges = [
        pack_edge(
            e,
            entities[e.src_id],
            entities[e.dst_id],
            sign_rule(rules, e),
            link_evidence(reader, _edge_slot_evidence(spec, e), shock.as_of, strict),
        )
        for e in first_hop(spec.edges, hub.entity_id)
        if e.dst_id in entities
    ]
    pack = JudgePack(
        schema_version=SCHEMA_VERSION,
        map_version=J_MAP_VERSION,
        mode=PackMode.HYPOTHETICAL,
        hub_id=hub.entity_id,
        hub_name=hub.name,
        hub_direction=None,
        shock_class=shock.shock_class,
        baseline_sign=spec_baseline_sign(spec),
        passages=numbered(hypothetical_texts(shock, hub.name)),
        edges=edges,
        as_of=shock.as_of,
    )
    names = {k: entity_names(v) for k, v in sorted(entities.items())}
    return JudgeInput(pack, names)


def previous_session(day: date) -> date:
    earlier = day - timedelta(days=1)
    while not is_session(earlier):
        earlier -= timedelta(days=1)
    return earlier


def hub_day_window(day: date) -> tuple[datetime, datetime]:
    before = previous_session(day)
    start = datetime.combine(before, closing_time(before), NEW_YORK)
    return start, datetime.combine(day, closing_time(day), NEW_YORK)


def _ordered_hits(
    hits: Sequence[AcceptedFiling], hub_cik: str | None, start: datetime, end: datetime
) -> list[AcceptedFiling]:
    inside = sorted((h for h in hits if start < h.accepted_at <= end), key=lambda h: h.accepted_at)
    ordered = [h for h in inside if h.cik == hub_cik] + [h for h in inside if h.cik != hub_cik]
    first: dict[str, AcceptedFiling] = {}
    for hit in ordered:
        first.setdefault(hit.url, hit)
    return list(first.values())


async def document_passages(
    graph: HubDayGraph, filings: HubDayFilings, hub: Entity, day: date
) -> list[ShockPassage]:
    ciks = sorted(
        {e.cik for e in graph.list_entities() if e.cik} | ({hub.cik} if hub.cik else set())
    )
    start, end = hub_day_window(day)
    hits = await filings.filings_between(ciks, start, end, list(HUB_DAY_FORMS))
    passages: list[ShockPassage] = []
    documents = 0
    for hit in _ordered_hits(hits, hub.cik, start, end):
        if documents >= MAX_DOCS:
            break
        try:
            document, text = await filings.fetch(hit.url)
        except (ExternalSourceError, NotFoundError):
            continue
        kept = document_paragraphs(text, MAX_DOC_CHARS)
        if not kept:
            continue
        stored = graph.add_document(document, text)
        documents += 1
        passages.extend(
            ShockPassage(
                passage_id=passage_id(len(passages) + i),
                text=p.text,
                doc_id=stored.doc_id,
                span_start=p.start,
                span_end=p.end,
            )
            for i, p in enumerate(kept)
        )
    return passages


async def hub_day_input(
    ticket: Ticket,
    graph: HubDayGraph,
    filings: HubDayFilings,
    sign_rules: Mapping[str, SignRule],
    baseline_sign: BaselineSign,
) -> JudgeInput:
    hub = graph.get_entity(ticket.hub)
    passages = await document_passages(graph, filings, hub, ticket.date)
    for text in (
        direction_text(hub.name, ticket.direction),
        earnings_text(hub.name, ticket.earnings),
    ):
        passages.append(ShockPassage(passage_id=passage_id(len(passages)), text=text))
    subgraph = graph.neighbourhood(hub.entity_id, 1, ticket.date)
    entities = {e.entity_id: e for e in subgraph.entities}
    entities[hub.entity_id] = hub
    edges = [
        pack_edge(
            e,
            hub,
            entities[e.dst_id],
            sign_rule(sign_rules, e),
            link_evidence(graph, e.evidence_ids, ticket.date, True),
        )
        for e in first_hop(subgraph.edges, hub.entity_id)
        if e.dst_id in entities
    ]
    pack = JudgePack(
        schema_version=SCHEMA_VERSION,
        map_version=J_MAP_VERSION,
        mode=PackMode.HUB_DAY,
        hub_id=hub.entity_id,
        hub_name=hub.name,
        hub_direction=ticket.direction,
        shock_class=None,
        baseline_sign=baseline_sign,
        passages=passages,
        edges=edges,
        as_of=ticket.date,
    )
    names = {k: entity_names(v) for k, v in sorted(entities.items())}
    return JudgeInput(pack, names)
