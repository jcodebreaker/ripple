from pathlib import Path

from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import Claim, Document, Evidence
from ripple_data.doc_ids import doc_id_for, storage_path_for, text_sha256
from ripple_data.kb.db import Database
from ripple_data.kb.rows import claim_from, document_from
from ripple_data.kb.timefmt import dt_text, opt_date_text


def _document_values(d: Document) -> tuple[object, ...]:
    return (
        d.doc_id,
        d.url,
        d.title,
        d.publisher,
        d.form_type,
        d.tier.value,
        opt_date_text(d.published_at),
        dt_text(d.fetched_at),
        d.sha256,
        d.storage_path,
    )


def _claim_values(c: Claim) -> tuple[object, ...]:
    return (
        c.claim_id,
        c.doc_id,
        c.span_start,
        c.span_end,
        c.quote,
        c.slot_kind.value,
        c.subject_id,
        c.object_id,
        c.value,
        c.unit.value,
        c.period,
        c.extractor_model,
        c.verifier_result.value,
        dt_text(c.created_at),
    )


class DocumentStore:
    def __init__(self, database: Database, docs_dir: Path) -> None:
        self._db = database
        self.docs_dir = docs_dir

    def document(self, doc_id: str) -> Document:
        row = self._db.execute("SELECT * FROM document WHERE doc_id = ?", (doc_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"unknown document {doc_id}")
        return document_from(row)

    def document_text(self, doc_id: str) -> str:
        document = self.document(doc_id)
        for path in (storage_path_for(self.docs_dir, document.sha256), Path(document.storage_path)):
            if path.is_file():
                return path.read_text("utf-8")
        raise NotFoundError(f"text of document {doc_id} is missing from {self.docs_dir}")

    def add_document(self, document: Document, text: str) -> Document:
        digest = text_sha256(text)
        if document.sha256 != digest or document.doc_id != doc_id_for(digest):
            raise ValidationFailed(f"document {document.doc_id} does not match its text hash")
        path = storage_path_for(self.docs_dir, digest)
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
        self._db.execute(
            "INSERT OR IGNORE INTO document VALUES (?,?,?,?,?,?,?,?,?,?)",
            _document_values(document),
        )
        return self.document(document.doc_id)

    def add_claim(self, claim: Claim) -> Claim:
        self.document(claim.doc_id)
        self._db.execute(
            "INSERT OR REPLACE INTO claim VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            _claim_values(claim),
        )
        return claim

    def claim(self, claim_id: str) -> Claim:
        row = self._db.execute("SELECT * FROM claim WHERE claim_id = ?", (claim_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"unknown evidence {claim_id}")
        return claim_from(row)

    def evidence(self, evidence_ids: list[str]) -> list[Evidence]:
        result = []
        with self._db.snapshot():
            for evidence_id in evidence_ids:
                claim = self.claim(evidence_id)
                result.append(scored_evidence(claim, self.document(claim.doc_id)))
        return result

    def cached(self, url: str) -> tuple[Document, str] | None:
        row = self._db.execute("SELECT doc_id FROM fetch_cache WHERE url = ?", (url,)).fetchone()
        if row is None:
            return None
        doc_id = str(row[0])
        return self.document(doc_id), self.document_text(doc_id)

    def store(self, url: str, document: Document, text: str) -> Document:
        with self._db.transaction():
            stored = self.add_document(document, text)
            self._db.execute(
                "INSERT OR REPLACE INTO fetch_cache VALUES (?,?,?)",
                (url, stored.doc_id, dt_text(document.fetched_at)),
            )
        return stored
