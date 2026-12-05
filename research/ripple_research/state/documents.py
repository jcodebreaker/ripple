import asyncio

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import RippleError
from ripple_contracts.evidence import fetch_allowed, tier_from_url
from ripple_contracts.models import Document, FilingMeta
from ripple_contracts.protocols import FilingSource, KnowledgeBase
from ripple_research.errors import UrlNotAllowedError


def check_url(url: str) -> None:
    if not fetch_allowed(url):
        raise UrlNotAllowedError(
            f"{url[:200]} is not an allowed source (https on sec.gov or a covered company's site)"
        )


class DocumentStore:
    def __init__(self, filings: FilingSource, kb: KnowledgeBase) -> None:
        self._filings = filings
        self._kb = kb
        self._cache: dict[str, tuple[Document, str]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._meta: dict[str, FilingMeta | None] = {}

    async def fetch(self, url: str) -> tuple[Document, str]:
        check_url(url)
        async with self._locks.setdefault(url, asyncio.Lock()):
            if url not in self._cache:
                document, text = await self._filings.fetch(url)
                check_url(document.url)
                tiered = document.model_copy(update={"tier": tier_from_url(document.url)})
                stored = self._kb.add_document(tiered, text)
                self._cache[url] = (stored, text)
            return self._cache[url]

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
