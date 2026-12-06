import hashlib
import re
from datetime import date

from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.judgement import JudgementSet, JudgePack, pack_hash
from ripple_contracts.models import (
    Claim,
    Document,
    Edge,
    Entity,
    EventRecord,
    Evidence,
    LedgerEntry,
    MarketState,
    ModelParam,
    ScenarioSpec,
    Snapshot,
    Subgraph,
)
from ripple_testing.edge_versions import is_replaced_by, is_visible
from ripple_testing.ledger_chain import GENESIS_HASH, chain_entry, chain_is_valid
from ripple_testing.mini_kb import MiniKBData, load_mini_kb


def _names(entity: Entity) -> list[str]:
    return [entity.entity_id, entity.name, entity.short_name, entity.ticker, *entity.aliases]


def _mentions(haystack: str, name: str) -> bool:
    pattern = r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)"
    return re.search(pattern, haystack) is not None


def _pick_version[T](store: dict[tuple[str, int], T], run_id: str, version: int | None) -> T:
    versions = [v for r, v in store if r == run_id]
    if not versions:
        raise NotFoundError(f"no stored versions for run {run_id}")
    chosen = max(versions) if version is None else version
    if (run_id, chosen) not in store:
        raise NotFoundError(f"run {run_id} has no version {chosen}")
    return store[(run_id, chosen)]


class InMemoryKB:
    def __init__(self, data: MiniKBData | None = None) -> None:
        source = data if data is not None else load_mini_kb()
        self._entities = {e.entity_id: e for e in source.entities}
        self._states = {s.entity_id: s for s in source.market_states}
        self._edges: list[Edge] = list(source.edges)
        self._documents = {d.document.doc_id: d.document for d in source.documents}
        self._texts = {d.document.doc_id: d.text for d in source.documents}
        self._claims = {e.claim.claim_id: e.claim for e in source.evidence}
        self._evidence = {e.evidence_id: e for e in source.evidence}
        self._events = {e.event_id: e for e in source.events}
        self._params = list(source.model_params)
        self._theme_vol_daily = source.theme_vol_daily
        self._specs: dict[tuple[str, int], ScenarioSpec] = {}
        self._snapshots: dict[tuple[str, int], Snapshot] = {}
        self._ledger: list[LedgerEntry] = []
        self._judgements: dict[str, tuple[JudgementSet, JudgePack]] = {}
        self._judged_specs: dict[str, str] = {}

    def list_entities(self) -> list[Entity]:
        return [self._entities[k] for k in sorted(self._entities)]

    def get_entity(self, entity_id: str) -> Entity:
        if entity_id not in self._entities:
            raise NotFoundError(f"unknown entity {entity_id}")
        return self._entities[entity_id]

    def resolve_entity(self, text: str) -> list[Entity]:
        haystack = text.casefold()
        return [e for e in self.list_entities() if any(_mentions(haystack, n) for n in _names(e))]

    def neighbourhood(self, entity_id: str, hops: int, as_of: date | None = None) -> Subgraph:
        self.get_entity(entity_id)
        visible = self._visible_edges(as_of)
        distance = {entity_id: 0}
        frontier = {entity_id}
        for hop in range(1, hops + 1):
            reached = {e.dst_id for e in visible if e.src_id in frontier} - distance.keys()
            distance.update(dict.fromkeys(sorted(reached), hop))
            frontier = reached
        edges = [e for e in visible if e.src_id in distance and e.dst_id in distance]
        entities = [self._entities[k] for k in sorted(distance)]
        return Subgraph(entities=entities, edges=edges, hops=dict(sorted(distance.items())))

    def edges_between(self, entity_ids: list[str], as_of: date | None = None) -> list[Edge]:
        wanted = set(entity_ids)
        return [e for e in self._visible_edges(as_of) if e.src_id in wanted and e.dst_id in wanted]

    def edge_history(self, edge_id: str) -> list[Edge]:
        return [e for e in self._edges if e.edge_id == edge_id]

    def market_state(self, entity_ids: list[str]) -> list[MarketState]:
        missing = [k for k in entity_ids if k not in self._states]
        if missing:
            raise NotFoundError(f"no market state for {', '.join(missing)}")
        return [self._states[k] for k in entity_ids]

    def theme_vol_daily(self) -> float:
        return self._theme_vol_daily

    def events(self, shock_class: str) -> list[EventRecord]:
        chosen = [e for e in self._events.values() if e.shock_class == shock_class]
        return sorted(chosen, key=lambda e: (e.event_date, e.event_id))

    def add_event(self, event: EventRecord) -> EventRecord:
        self._events[event.event_id] = event
        return event

    def model_params(self) -> list[ModelParam]:
        return sorted(self._params, key=lambda p: p.name)

    def evidence(self, evidence_ids: list[str]) -> list[Evidence]:
        return [self._evidence_for(k) for k in evidence_ids]

    def document(self, doc_id: str) -> Document:
        if doc_id not in self._documents:
            raise NotFoundError(f"unknown document {doc_id}")
        return self._documents[doc_id]

    def document_text(self, doc_id: str) -> str:
        self.document(doc_id)
        return self._texts[doc_id]

    def add_document(self, document: Document, text: str) -> Document:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if document.sha256 != digest or document.doc_id != "doc_" + digest[:16]:
            raise ValidationFailed(f"document {document.doc_id} does not match its text hash")
        stored = self._documents.setdefault(document.doc_id, document)
        self._texts.setdefault(document.doc_id, text)
        return stored

    def add_claim(self, claim: Claim) -> Claim:
        self.document(claim.doc_id)
        self._claims[claim.claim_id] = claim
        return claim

    def upsert_edge(self, edge: Edge) -> Edge:
        self.get_entity(edge.src_id)
        self.get_entity(edge.dst_id)
        self._edges = [
            e.model_copy(update={"superseded_at": edge.recorded_at})
            if is_replaced_by(e, edge)
            else e
            for e in self._edges
        ]
        self._edges.append(edge)
        return edge

    def save_spec(self, spec: ScenarioSpec) -> None:
        self._specs[(spec.run_id, spec.spec_version)] = spec

    def load_spec(self, run_id: str, spec_version: int | None = None) -> ScenarioSpec:
        return _pick_version(self._specs, run_id, spec_version)

    def save_snapshot(self, snapshot: Snapshot) -> None:
        self._snapshots[(snapshot.run_id, snapshot.version)] = snapshot

    def load_snapshot(self, run_id: str, version: int | None = None) -> Snapshot:
        return _pick_version(self._snapshots, run_id, version)

    def ledger_append(self, entry: LedgerEntry) -> LedgerEntry:
        prev_hash = self._ledger[-1].entry_hash if self._ledger else GENESIS_HASH
        chained = chain_entry(entry, len(self._ledger) + 1, prev_hash)
        self._ledger.append(chained)
        return chained

    def ledger_entries(self, limit: int) -> list[LedgerEntry]:
        return list(reversed(self._ledger))[:limit]

    def ledger_verify(self) -> bool:
        return chain_is_valid(self._ledger)

    def save_judgement_set(
        self, judgement_set: JudgementSet, pack: JudgePack, spec_hash: str
    ) -> None:
        if pack_hash(pack) != judgement_set.pack_hash:
            raise ValidationFailed(f"judgement set {judgement_set.key} was not made from this pack")
        kept = self._judged_specs.get(spec_hash, judgement_set.key)
        if kept != judgement_set.key:
            raise ValidationFailed(f"spec {spec_hash} already has judgement set {kept}")
        self._judgements.setdefault(judgement_set.key, (judgement_set, pack))
        self._judged_specs.setdefault(spec_hash, judgement_set.key)

    def load_judgement_set(self, key: str) -> JudgementSet | None:
        found = self._judgements.get(key)
        return None if found is None else found[0]

    def judgement_set_for_spec(self, spec_hash: str) -> JudgementSet | None:
        key = self._judged_specs.get(spec_hash)
        return None if key is None else self.load_judgement_set(key)

    def judgement_pack(self, key: str) -> JudgePack | None:
        found = self._judgements.get(key)
        return None if found is None else found[1]

    def _visible_edges(self, as_of: date | None) -> list[Edge]:
        return sorted(
            (e for e in self._edges if is_visible(e, as_of)),
            key=lambda e: (e.edge_id, e.valid_from),
        )

    def _evidence_for(self, evidence_id: str) -> Evidence:
        if evidence_id in self._evidence:
            return self._evidence[evidence_id]
        if evidence_id not in self._claims:
            raise NotFoundError(f"unknown evidence {evidence_id}")
        claim = self._claims[evidence_id]
        return scored_evidence(claim, self.document(claim.doc_id))
