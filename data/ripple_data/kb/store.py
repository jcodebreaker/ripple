import sqlite3
from datetime import date
from pathlib import Path

from ripple_contracts.judgement import JudgementSet, JudgePack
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
from ripple_data.kb.db import Database
from ripple_data.kb.documents import DocumentStore
from ripple_data.kb.events import EventStore, ReactionFn
from ripple_data.kb.graph import GraphStore
from ripple_data.kb.judgements import JudgementSetStore
from ripple_data.kb.ledger import Ledger
from ripple_data.kb.market import MarketStore
from ripple_data.kb.profiles import ProfileFactStore
from ripple_data.kb.runs import RunArtifactStore


class SqliteKB:
    def __init__(self, db_path: Path, docs_dir: Path, reactions: ReactionFn | None = None) -> None:
        self.database = Database(db_path)
        self.graph = GraphStore(self.database)
        self.documents = DocumentStore(self.database, docs_dir)
        self.market = MarketStore(self.database)
        self.event_store = EventStore(self.database, reactions)
        self.runs = RunArtifactStore(self.database)
        self.ledger = Ledger(self.database)
        self.profiles = ProfileFactStore(self.database)
        self.judgements = JudgementSetStore(self.database)

    @property
    def connection(self) -> sqlite3.Connection:
        return self.database.connection

    def close(self) -> None:
        self.database.close()

    def list_entities(self) -> list[Entity]:
        return self.graph.list_entities()

    def get_entity(self, entity_id: str) -> Entity:
        return self.graph.get_entity(entity_id)

    def resolve_entity(self, text: str) -> list[Entity]:
        return self.graph.resolve_entity(text)

    def neighbourhood(self, entity_id: str, hops: int, as_of: date | None = None) -> Subgraph:
        return self.graph.neighbourhood(entity_id, hops, as_of)

    def edges_between(self, entity_ids: list[str], as_of: date | None = None) -> list[Edge]:
        return self.graph.edges_between(entity_ids, as_of)

    def edge_history(self, edge_id: str) -> list[Edge]:
        return self.graph.edge_history(edge_id)

    def market_state(self, entity_ids: list[str]) -> list[MarketState]:
        return self.market.market_state(entity_ids)

    def theme_vol_daily(self) -> float:
        return self.market.theme_vol_daily()

    def events(self, shock_class: str) -> list[EventRecord]:
        return self.event_store.events(shock_class)

    def add_event(self, event: EventRecord) -> EventRecord:
        return self.event_store.add_event(event)

    def model_params(self) -> list[ModelParam]:
        return self.market.model_params()

    def evidence(self, evidence_ids: list[str]) -> list[Evidence]:
        return self.documents.evidence(evidence_ids)

    def document(self, doc_id: str) -> Document:
        return self.documents.document(doc_id)

    def document_text(self, doc_id: str) -> str:
        return self.documents.document_text(doc_id)

    def add_document(self, document: Document, text: str) -> Document:
        return self.documents.add_document(document, text)

    def add_claim(self, claim: Claim) -> Claim:
        return self.documents.add_claim(claim)

    def upsert_edge(self, edge: Edge) -> Edge:
        return self.graph.upsert_edge(edge)

    def save_spec(self, spec: ScenarioSpec) -> None:
        self.runs.save_spec(spec)

    def load_spec(self, run_id: str, spec_version: int | None = None) -> ScenarioSpec:
        return self.runs.load_spec(run_id, spec_version)

    def save_snapshot(self, snapshot: Snapshot) -> None:
        self.runs.save_snapshot(snapshot)

    def load_snapshot(self, run_id: str, version: int | None = None) -> Snapshot:
        return self.runs.load_snapshot(run_id, version)

    def ledger_append(self, entry: LedgerEntry) -> LedgerEntry:
        return self.ledger.append(entry)

    def ledger_entries(self, limit: int) -> list[LedgerEntry]:
        return self.ledger.entries(limit)

    def ledger_verify(self) -> bool:
        return self.ledger.verify()

    def save_judgement_set(
        self, judgement_set: JudgementSet, pack: JudgePack, spec_hash: str
    ) -> None:
        self.judgements.save_judgement_set(judgement_set, pack, spec_hash)

    def load_judgement_set(self, key: str) -> JudgementSet | None:
        return self.judgements.load_judgement_set(key)

    def judgement_set_for_spec(self, spec_hash: str) -> JudgementSet | None:
        return self.judgements.judgement_set_for_spec(spec_hash)

    def judgement_pack(self, key: str) -> JudgePack | None:
        return self.judgements.judgement_pack(key)
