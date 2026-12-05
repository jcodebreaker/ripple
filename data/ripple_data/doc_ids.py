import hashlib
from datetime import date, datetime
from pathlib import Path

from ripple_contracts.enums import SourceTier
from ripple_contracts.models import Document


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def doc_id_for(sha256: str) -> str:
    return "doc_" + sha256[:16]


def storage_path_for(docs_dir: Path, sha256: str) -> Path:
    return docs_dir / f"{sha256}.txt"


def make_document(
    *,
    url: str,
    text: str,
    title: str,
    publisher: str,
    form_type: str | None,
    tier: SourceTier,
    published_at: date | None,
    fetched_at: datetime,
    docs_dir: Path,
) -> Document:
    digest = text_sha256(text)
    return Document(
        doc_id=doc_id_for(digest),
        url=url,
        title=title,
        publisher=publisher,
        form_type=form_type,
        tier=tier,
        published_at=published_at,
        fetched_at=fetched_at,
        sha256=digest,
        storage_path=str(storage_path_for(docs_dir, digest)),
    )
