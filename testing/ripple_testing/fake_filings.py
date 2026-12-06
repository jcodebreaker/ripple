import hashlib
from datetime import UTC, datetime
from pathlib import Path

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import AcceptedFiling, Document, FilingHit, FilingMeta

FAKE_BASE_URL = "https://filings.example.test/"
FAKE_CIK = "0000000000"
FAKE_FORM = "10-K"
FETCHED_AT = datetime(2026, 1, 1, tzinfo=UTC)
SNIPPET_CHARS = 200


class FakeFilingSource:
    def __init__(
        self,
        directory: Path,
        urls: dict[str, str] | None = None,
        meta: dict[str, FilingMeta] | None = None,
    ) -> None:
        names = sorted(p.name for p in directory.glob("*.txt"))
        mapped = dict(urls or {})
        named = {FAKE_BASE_URL + n: n for n in names if n not in mapped.values()}
        self._directory = directory
        self._files = {**named, **mapped}
        self._meta = dict(meta or {})

    async def search(
        self, query: str, forms: list[str], ciks: list[str], limit: int
    ) -> list[FilingHit]:
        terms = [t for t in query.casefold().split() if t]
        hits = []
        for url in sorted(self._files):
            text = self._read(url)
            folded = text.casefold()
            if terms and all(t in folded for t in terms):
                start = max(0, folded.index(terms[0]) - SNIPPET_CHARS // 2)
                hits.append(
                    FilingHit(
                        url=url,
                        title=_title(text),
                        form_type=forms[0] if forms else FAKE_FORM,
                        cik=ciks[0] if ciks else FAKE_CIK,
                        filed_at=FETCHED_AT.date(),
                        snippet=text[start : start + SNIPPET_CHARS],
                    )
                )
        return hits[:limit]

    async def fetch(self, url: str) -> tuple[Document, str]:
        text = self._read(url)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        document = Document(
            doc_id="doc_" + digest[:16],
            url=url,
            title=_title(text),
            publisher="Fake filings",
            form_type=FAKE_FORM,
            tier=SourceTier.FILING,
            published_at=None,
            fetched_at=FETCHED_AT,
            sha256=digest,
            storage_path=str(self._directory / self._files[url]),
        )
        return document, text

    async def filing_meta(self, url: str) -> FilingMeta | None:
        return self._meta.get(url)

    async def filings_between(
        self, ciks: list[str], start: datetime, end: datetime, forms: list[str]
    ) -> list[AcceptedFiling]:
        found = {
            (accepted, url): meta
            for url, meta in self._meta.items()
            if (accepted := meta.accepted_at) is not None
            and start < accepted <= end
            and meta.registrant_cik in ciks
            and meta.form_type in forms
            and url in self._files
        }
        return [
            AcceptedFiling(
                url=url,
                title=meta.registrant_name,
                form_type=meta.form_type,
                cik=meta.registrant_cik,
                filed_at=meta.filed,
                snippet=self._read(url)[:SNIPPET_CHARS],
                accepted_at=accepted,
            )
            for (accepted, url), meta in sorted(found.items(), key=lambda item: item[0])
        ]

    def _read(self, url: str) -> str:
        if url not in self._files:
            raise NotFoundError(f"no fake filing for {url}")
        return (self._directory / self._files[url]).read_text("utf-8")


def _title(text: str) -> str:
    first = next((line.strip() for line in text.splitlines() if line.strip()), "Untitled")
    return first[:SNIPPET_CHARS]
