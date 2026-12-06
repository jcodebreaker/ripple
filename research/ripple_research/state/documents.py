import asyncio
import hashlib
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import RippleError
from ripple_contracts.evidence import fetch_allowed, tier_from_url
from ripple_contracts.models import Document, FilingMeta
from ripple_contracts.protocols import FilingSource, KnowledgeBase
from ripple_contracts.search import ExtractedPage
from ripple_research.errors import UrlNotAllowedError
from ripple_research.search.service import SearchService

MIN_READABLE_CHARS = 500
CHALLENGE_MARKERS = (
    "captcha",
    "cf-chl",
    "just a moment",
    "access denied",
    "enable javascript",
    "enable cookies",
)


@dataclass(frozen=True)
class StoredPage:
    document: Document
    text: str
    cost_usd: float = 0.0
    extracted_by: str | None = None


def check_url(url: str) -> None:
    if not fetch_allowed(url):
        raise UrlNotAllowedError(
            f"{url[:200]} is not an allowed source (https on sec.gov or a covered company's site)"
        )


def visible_chars(text: str) -> int:
    return sum(not c.isspace() for c in text)


def provider_document(document: Document, page: ExtractedPage, provider: str) -> Document:
    digest = hashlib.sha256(page.text.encode("utf-8")).hexdigest()
    dates = [d for d in (document.published_at, page.published_at) if d is not None]
    return document.model_copy(
        update={
            "doc_id": "doc_" + digest[:16],
            "title": page.title or document.title,
            "publisher": f"{document.publisher} (text from {provider} extract)",
            "form_type": None,
            "published_at": max(dates, default=None),
            "sha256": digest,
            "storage_path": str(Path(document.storage_path).with_name(f"{digest}.txt")),
        }
    )


class DocumentStore:
    def __init__(
        self, filings: FilingSource, kb: KnowledgeBase, reader: SearchService | None = None
    ) -> None:
        self._filings = filings
        self._kb = kb
        self._reader = reader
        self._cache: dict[str, StoredPage] = {}
        self._tried: set[str] = set()
        self._locks: dict[str, asyncio.Lock] = {}
        self._meta: dict[str, FilingMeta | None] = {}

    async def fetch(self, url: str) -> tuple[Document, str]:
        page = await self.read(url)
        return page.document, page.text

    async def read(
        self, url: str, *, as_of: date | None = None, fallback: bool = True
    ) -> StoredPage:
        check_url(url)
        async with self._locks.setdefault(url, asyncio.Lock()):
            cached = self._cache.get(url)
            if cached is None:
                document, text = await self._filings.fetch(url)
                check_url(document.url)
                tiered = document.model_copy(update={"tier": tier_from_url(document.url)})
                cached = self._keep(url, StoredPage(tiered, text))
            if not fallback or url in self._tried or not self._wants_fallback(cached, as_of):
                return cached
            self._tried.add(url)
            read = await self._extract(cached)
            if read.extracted_by is None:
                return read
            kept = self._keep(url, read)
            return replace(kept, cost_usd=read.cost_usd)

    def _keep(self, url: str, page: StoredPage) -> StoredPage:
        stored = self._kb.add_document(page.document, page.text)
        self._cache[url] = StoredPage(stored, page.text, extracted_by=page.extracted_by)
        return self._cache[url]

    def _wants_fallback(self, page: StoredPage, as_of: date | None) -> bool:
        document = page.document
        if self._reader is None or page.extracted_by is not None:
            return False
        if document.tier != SourceTier.COMPANY_IR or visible_chars(page.text) >= MIN_READABLE_CHARS:
            return False
        if (
            as_of is not None
            and document.published_at is not None
            and document.published_at > as_of
        ):
            return False
        folded = page.text.casefold()
        return not any(marker in folded for marker in CHALLENGE_MARKERS)

    async def _extract(self, fetched: StoredPage) -> StoredPage:
        document, text = fetched.document, fetched.text
        read = await self._reader.extract_page(document.url) if self._reader else None
        if read is None:
            return fetched
        page = read.page
        if page is None or visible_chars(page.text) <= visible_chars(text):
            return replace(fetched, cost_usd=read.cost_usd)
        extracted = provider_document(document, page, read.provider)
        return StoredPage(extracted, page.text, read.cost_usd, read.provider)

    async def filing_meta(self, document: Document) -> FilingMeta | None:
        if document.tier != SourceTier.FILING:
            return None
        async with self._locks.setdefault("meta:" + document.url, asyncio.Lock()):
            if document.url not in self._meta:
                try:
                    meta = await self._filings.filing_meta(document.url)
                except RippleError:
                    meta = None
                self._meta[document.url] = meta if meta and meta.url == document.url else None
            return self._meta[document.url]
