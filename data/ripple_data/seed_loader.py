from dataclasses import dataclass

import structlog

from ripple_contracts import evidence as scoring
from ripple_contracts.enums import (
    Calendar,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    LagClass,
    SlotKind,
    VerifierResult,
)
from ripple_contracts.hashing import claim_id
from ripple_contracts.models import PIPELINE_VERSION, Claim, Document, Edge, Entity
from ripple_contracts.refs import EdgeField, EdgeId, EdgeSlot
from ripple_data.errors import SeedInvalidError
from ripple_data.kb.edge_versions import same_content
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.seeding.files import SeedFiles
from ripple_data.seeding.models import PriorTable, SeedClaim, SeedEdge
from ripple_data.seeding.numbers import value_span
from ripple_data.seeding.verify import verify_seed

EXTRACTOR = "seed_curation"
SLOT_SUFFIX: dict[SlotKind, EdgeField] = {
    SlotKind.EDGE_EXPOSURE: "exposure",
    SlotKind.EDGE_EXISTS: "exists",
    SlotKind.EDGE_SIGN: "sign",
}
SIGN_PRIOR = {EdgeType.SUPPLIER: 0.95, EdgeType.CUSTOMER: 0.85, EdgeType.RIVAL: 0.40}
EXPOSURE_KIND = {
    EdgeType.SUPPLIER: ExposureKind.REV_SHARE,
    EdgeType.CUSTOMER: ExposureKind.COGS_SHARE,
    EdgeType.RIVAL: ExposureKind.OVERLAP_SCORE,
}

log = structlog.get_logger("ripple_data.seed")


def slot_id_for(edge: EdgeId, slot_kind: SlotKind) -> str:
    return str(EdgeSlot(edge, SLOT_SUFFIX[slot_kind]))


def lag_class_for(basis: ExposureBasis, calendar: Calendar) -> LagClass:
    if basis == ExposureBasis.CLASS_PRIOR:
        return LagClass.DRIFT
    if calendar == Calendar.US:
        return LagClass.IMMEDIATE
    return LagClass.NEXT_SESSION


@dataclass(frozen=True)
class SeedCounts:
    entities: int
    documents: int
    claims: int
    edges: int
    events: int


class SeedLoader:
    def __init__(self, kb: SqliteKB, files: SeedFiles) -> None:
        self.kb = kb
        self.files = files
        self.priors: PriorTable = files.priors()
        self.by_url: dict[str, tuple[Document, str]] = {}
        self.entities: dict[str, Entity] = {}
        self.claims = 0

    def load(self) -> SeedCounts:
        report = verify_seed(self.files)
        if not report.ok:
            raise SeedInvalidError("seed is invalid: " + "; ".join(report.problems[:5]))
        for entity in self.files.entities():
            self.kb.graph.put_entity(entity)
            self.entities[entity.entity_id] = entity
        for seed_document in self.files.documents():
            document = seed_document.document(self.kb.documents.docs_dir)
            text = self.files.text(document.sha256)
            self.by_url[document.url] = (self.kb.add_document(document, text), text)
        edges = sorted(
            self.files.edges(), key=lambda e: (e.recorded_at, e.valid_to is None, e.valid_from)
        )
        added = sum(1 for edge in edges if self._edge(edge))
        events = self.files.events()
        for event in events:
            self.kb.add_event(event.record())
        counts = SeedCounts(len(self.entities), len(self.by_url), self.claims, added, len(events))
        log.info("seed_loaded", **counts.__dict__)
        return counts

    def _claim(self, edge: SeedEdge, seed: SeedClaim) -> Claim:
        edge_id = edge.edge_id
        document, text = self.by_url[seed.doc_url]
        span = scoring.find_span(text, seed.quote)
        if span is None:
            raise SeedInvalidError(f"quote not found in {seed.doc_url}")
        tied = None
        if seed.value is not None:
            try:
                tied = value_span(text, seed.quote, seed.value, seed.table, seed.period)
            except ValueError as error:
                raise SeedInvalidError(f"{edge_id}: {error}") from error
        slot_id = slot_id_for(EdgeId(edge.src_id, edge.dst_id, edge.type), seed.slot_kind)
        claim = Claim(
            claim_id=claim_id(document.doc_id, span, slot_id, seed.quote, value_span=tied),
            doc_id=document.doc_id,
            span_start=span[0],
            span_end=span[1],
            quote=seed.quote,
            slot_kind=seed.slot_kind,
            subject_id=seed.subject_id,
            object_id=seed.object_id,
            value=seed.value,
            unit=seed.unit,
            period=seed.period,
            extractor_model=EXTRACTOR,
            verifier_result=VerifierResult.EXACT,
            created_at=edge.recorded_at,
        )
        self.claims += 1
        return self.kb.add_claim(claim)

    def _edge(self, seed: SeedEdge) -> bool:
        claims = [self._claim(seed, c) for c in seed.claims]
        evidence = [
            scoring.scored_evidence(c, self.by_url[s.doc_url][0])
            for c, s in zip(claims, seed.claims, strict=True)
        ]
        confidence = scoring.confidence(evidence)
        edge = self.build_edge(seed, confidence, list(dict.fromkeys(c.claim_id for c in claims)))
        stored = self.kb.graph.stored_version(edge)
        if stored is not None:
            if not same_content(stored, edge):
                raise SeedInvalidError(
                    f"{edge.edge_id} ({edge.period}) recorded at {edge.recorded_at.isoformat()} "
                    "differs from the stored version; the seed is append-only"
                )
            return False
        latest = self.kb.graph.latest_recorded_at(edge.edge_id)
        if latest is not None and edge.recorded_at < latest:
            raise SeedInvalidError(
                f"{edge.edge_id} ({edge.period}) is recorded at {edge.recorded_at.isoformat()}, "
                f"earlier than the stored {latest.isoformat()}; the seed is append-only"
            )
        self.kb.upsert_edge(edge)
        return True

    def build_edge(self, seed: SeedEdge, confidence: float, evidence_ids: list[str]) -> Edge:
        p_exists = seed.p_exists if seed.p_exists is not None else self.priors.disclosed_p_exists
        n_eff = (
            seed.exposure_n_eff
            if seed.exposure_n_eff is not None
            else scoring.n_eff_for(confidence)
        )
        calendar = self.entities[seed.dst_id].calendar
        return Edge(
            edge_id=seed.edge_id,
            src_id=seed.src_id,
            dst_id=seed.dst_id,
            type=seed.type,
            exposure_kind=EXPOSURE_KIND[seed.type],
            exposure_basis=seed.exposure_basis,
            exposure_mean=seed.exposure_mean,
            exposure_n_eff=n_eff,
            p_exists=p_exists,
            sign_prior=SIGN_PRIOR[seed.type],
            lag_class=lag_class_for(seed.exposure_basis, calendar),
            period=seed.period,
            confidence=confidence,
            tier=seed.tier,
            inferred=seed.inferred,
            derivation=seed.derivation,
            valid_from=seed.valid_from,
            valid_to=seed.valid_to,
            recorded_at=seed.recorded_at,
            pipeline_version=PIPELINE_VERSION,
            evidence_ids=evidence_ids,
        )


def load_seed(kb: SqliteKB, files: SeedFiles) -> SeedCounts:
    return SeedLoader(kb, files).load()
