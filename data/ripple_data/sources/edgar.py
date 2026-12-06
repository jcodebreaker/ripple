import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from urllib.parse import urlencode, urlsplit

import httpx
import structlog

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.evidence import host_of, tier_from_url
from ripple_contracts.models import AcceptedFiling, Document, FilingHit, FilingMeta
from ripple_contracts.profile import FilingDocumentRef, FilingRef, Registrant
from ripple_contracts.settings import Settings
from ripple_data.doc_ids import make_document
from ripple_data.errors import DataError
from ripple_data.sources.clock import Clock, SystemClock
from ripple_data.sources.edgar_index import (
    EDGAR_ZONE,
    accepted_in,
    documents_in,
    filing_date_in,
    filing_meta_in,
)
from ripple_data.sources.edgar_models import SearchHit, SearchResponse, Submissions
from ripple_data.sources.html_text import html_to_text
from ripple_data.sources.sec_http import Fetched, PoliteHttp

SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{name}"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accession}-index.htm"
SEC_ROOT = "https://www.sec.gov"
ARCHIVE_PATH = re.compile(r"^/Archives/edgar/data/(\d+)/(\d{18})/")
HTML_MARKERS = ("text/html", "application/xhtml")

log = structlog.get_logger("ripple_data.edgar")


class FetchCache(Protocol):
    def cached(self, url: str) -> tuple[Document, str] | None: ...
    def store(self, url: str, document: Document, text: str) -> Document: ...


def archive_url(hit: SearchHit) -> str:
    cik = str(int(hit.source.ciks[0])) if hit.source.ciks else "0"
    name = hit.id.split(":", 1)[-1]
    return ARCHIVE_URL.format(cik=cik, folder=hit.source.adsh.replace("-", ""), name=name)


def index_url(url: str) -> str | None:
    if tier_from_url(url) != SourceTier.FILING:
        return None
    found = ARCHIVE_PATH.match(urlsplit(url).path)
    if found is None:
        return None
    cik, folder = found.groups()
    accession = f"{folder[:10]}-{folder[10:12]}-{folder[12:]}"
    return INDEX_URL.format(cik=cik, folder=folder, accession=accession)


@dataclass(frozen=True)
class FilingTimes:
    filed: date | None
    accepted: datetime | None


def _to_hit(hit: SearchHit) -> FilingHit:
    name = hit.source.display_names[0] if hit.source.display_names else hit.source.form
    return FilingHit(
        url=archive_url(hit),
        title=f"{name} {hit.source.form} filed {hit.source.file_date.isoformat()}",
        form_type=hit.source.form,
        cik=hit.source.ciks[0] if hit.source.ciks else "",
        filed_at=hit.source.file_date,
        snippet=f"{name}, {hit.source.form}, period ending {hit.source.period_ending or 'n/a'}",
    )


def window_hit(name: str, ref: FilingRef, cik: str, accepted: datetime) -> AcceptedFiling:
    period = ref.period_of_report.isoformat() if ref.period_of_report else "n/a"
    return AcceptedFiling(
        url=ref.url,
        title=f"{name} {ref.form_type} filed {ref.filed.isoformat()}",
        form_type=ref.form_type,
        cik=cik,
        filed_at=ref.filed,
        snippet=f"{name}, {ref.form_type}, period ending {period}",
        accepted_at=accepted,
    )


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def filing_refs(cik: str, found: Submissions) -> list[FilingRef]:
    recent = found.filings.recent
    refs: list[FilingRef] = []
    for index, accession in enumerate(recent.accession_number):
        filed = _day(recent.filing_date[index])
        if filed is None:
            continue
        folder = accession.replace("-", "")
        name = recent.primary_document[index]
        refs.append(
            FilingRef(
                accession=accession,
                url=ARCHIVE_URL.format(cik=str(int(cik)), folder=folder, name=name),
                form_type=recent.form[index],
                filed=filed,
                period_of_report=_day(recent.report_date[index]),
                items=[i for i in (recent.items[index : index + 1] or [""])[0].split(",") if i],
            )
        )
    return refs


def _text_of(fetched: Fetched) -> str:
    kind = fetched.response.headers.get("content-type", "")
    is_html = any(m in kind for m in HTML_MARKERS) or fetched.url.lower().endswith(
        (".htm", ".html")
    )
    return html_to_text(fetched.response.content) if is_html else fetched.response.text


class EdgarClient:
    def __init__(
        self,
        settings: Settings,
        cache: FetchCache,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self._clock = clock or SystemClock()
        self._http = PoliteHttp(settings, self._clock, transport)
        self._cache = cache
        self._docs_dir = settings.docs_dir
        self._on_close = on_close
        self._hits: dict[str, FilingHit] = {}
        self._index_pages: dict[str, str] = {}
        self._index_locks: dict[str, asyncio.Lock] = {}

    @property
    def requests(self) -> int:
        return self._http.requests

    async def aclose(self) -> None:
        await self._http.aclose()
        if self._on_close is not None:
            self._on_close()
            self._on_close = None

    async def get(self, url: str) -> httpx.Response:
        return (await self._http.get(url)).response

    async def search(
        self, query: str, forms: list[str], ciks: list[str], limit: int
    ) -> list[FilingHit]:
        params = {"q": query}
        if forms:
            params["forms"] = ",".join(forms)
        if ciks:
            params["ciks"] = ",".join(c.zfill(10) for c in ciks)
        response = await self.get(f"{SEARCH_URL}?{urlencode(params)}")
        parsed = SearchResponse.model_validate_json(response.content)
        hits = [_to_hit(h) for h in parsed.hits.hits[: max(0, limit)]]
        self._hits.update((h.url, h) for h in hits)
        return hits

    async def submissions(self, cik: str) -> Submissions:
        response = await self.get(SUBMISSIONS_URL.format(cik=cik.zfill(10)))
        return Submissions.model_validate_json(response.content)

    async def registrant(self, cik: str) -> Registrant:
        found = await self.submissions(cik)
        return Registrant(
            cik=cik,
            name=found.name,
            sic=found.sic or None,
            sic_description=found.sic_description or None,
            filings=filing_refs(cik, found),
        )

    async def _accepted(
        self, cik: str, start: datetime, end: datetime, forms: set[str]
    ) -> list[AcceptedFiling]:
        found = await self.submissions(cik)
        first, last = start.astimezone(EDGAR_ZONE).date(), end.astimezone(EDGAR_ZONE).date()
        kept: list[AcceptedFiling] = []
        for ref in filing_refs(cik, found):
            if ref.form_type not in forms or not first <= ref.filed <= last:
                continue
            accepted = (await self.filing_times(ref.url)).accepted
            if accepted is not None and start < accepted <= end:
                kept.append(window_hit(found.name, ref, cik, accepted))
        return kept

    async def filings_between(
        self, ciks: list[str], start: datetime, end: datetime, forms: list[str]
    ) -> list[AcceptedFiling]:
        if start.tzinfo is None or end.tzinfo is None:
            raise DataError("a filing window needs timezone-aware bounds")
        found: list[AcceptedFiling] = []
        for cik in dict.fromkeys(ciks):
            found += await self._accepted(cik, start, end, set(forms))
        found.sort(key=lambda hit: (hit.accepted_at, hit.url))
        self._hits.update((h.url, h) for h in found)
        return found

    async def filing_documents(self, url: str) -> list[FilingDocumentRef]:
        page = await self._index_page(url)
        if page is None:
            return []
        return [
            FilingDocumentRef(url=SEC_ROOT + path, document_type=kind, description=text)
            for path, kind, text in documents_in(page)
        ]

    async def fetch(self, url: str) -> tuple[Document, str]:
        cached = self._cache.cached(url)
        if cached is not None:
            return cached
        fetched = await self._http.get(url)
        text = _text_of(fetched)
        hit = self._hits.get(url) or self._hits.get(fetched.url)
        published = hit.filed_at if hit else await self.filing_date(fetched.url)
        document = self._describe(fetched.url, text, hit, published, self._clock.now())
        stored = self._cache.store(url, document, text)
        if fetched.url != url:
            self._cache.store(fetched.url, document, text)
        return stored, text

    async def filing_date(self, url: str) -> date | None:
        return (await self.filing_times(url)).filed

    async def _index_page(self, url: str) -> str | None:
        index = index_url(url)
        if index is None:
            return None
        async with self._index_locks.setdefault(index, asyncio.Lock()):
            if index not in self._index_pages:
                try:
                    self._index_pages[index] = (await self.get(index)).text
                except ExternalSourceError as error:
                    log.warning("filing_index_unavailable", url=url, error=str(error))
                    return None
        return self._index_pages[index]

    async def filing_times(self, url: str) -> FilingTimes:
        page = await self._index_page(url)
        if page is None:
            return FilingTimes(None, None)
        return FilingTimes(filing_date_in(page), accepted_in(page))

    async def filing_meta(self, url: str) -> FilingMeta | None:
        page = await self._index_page(url)
        if page is None:
            return None
        meta = filing_meta_in(page, url)
        if meta is None:
            log.warning("filing_meta_unreadable", url=url)
        return meta

    def _describe(
        self,
        url: str,
        text: str,
        hit: FilingHit | None,
        published: date | None,
        fetched_at: datetime,
    ) -> Document:
        tier = tier_from_url(url)
        return make_document(
            url=url,
            text=text,
            title=hit.title if hit else url.rsplit("/", 1)[-1],
            publisher="SEC EDGAR" if tier == SourceTier.FILING else host_of(url),
            form_type=hit.form_type if hit else None,
            tier=tier,
            published_at=published,
            fetched_at=fetched_at,
            docs_dir=self._docs_dir,
        )
