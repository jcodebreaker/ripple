import re
from collections.abc import Iterable
from typing import Protocol
from urllib.parse import unquote_plus, urlsplit, urlunsplit

import structlog

from ripple_contracts.enums import SourceTier
from ripple_contracts.evidence import (
    FILING_DOMAINS,
    HOST_PATTERN,
    fetch_allowed,
    filing_host,
    host_of,
    normalise,
    user_content_path,
)
from ripple_contracts.search import (
    ExtractedPage,
    SearchRequest,
    SearchResponse,
    admissible,
)
from ripple_research.errors import SearchFailedError
from ripple_research.search.service import SearchOutcome, SearchService

log = structlog.get_logger("ripple_research.search")


OFFICIAL_DOMAINS: tuple[str, ...] = (
    "bis.doc.gov",
    "eia.gov",
    "federalregister.gov",
    "federalreserve.gov",
    "iea.org",
    "imf.org",
    "opec.org",
    "treasury.gov",
    "ustr.gov",
)
WIRE_DOMAINS: tuple[str, ...] = ("apnews.com", "bloomberg.com", "reuters.com")
TIER_DOMAINS: dict[SourceTier, tuple[str, ...]] = {
    SourceTier.FILING: tuple(sorted(FILING_DOMAINS)),
    SourceTier.OFFICIAL: OFFICIAL_DOMAINS,
    SourceTier.NEWS: WIRE_DOMAINS,
}
FIGURE_TIERS = frozenset({SourceTier.FILING, SourceTier.OFFICIAL})
WORLD_TIERS = frozenset(TIER_DOMAINS)
FILING_HOST = "www.sec.gov"
FILING_PATH = "/archives/edgar/data/"
OFFICIAL_PARAMS = frozenset({"id", "option", "sdid", "series", "view"})
REDIRECT_MARKS = ("://", "%2f", "%3a", "/", "\\")
REDIRECT_WORDS = frozenset({"url", "redirect", "next", "to", "goto", "return", "target"})
ECHO_WORDS = 3
WORD = re.compile(r"[^\W_]+")


def _on(host: str, domains: Iterable[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _clean_https(url: str) -> bool:
    if any(char.isspace() or char == "\\" or not char.isprintable() for char in url):
        return False
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    return parts.port in (None, 443) and HOST_PATTERN.fullmatch(parts.hostname or "") is not None


def _path_only(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _archive_filing(url: str) -> bool:
    parts = urlsplit(url)
    plain = not parts.query and not parts.fragment and "?" not in url and "#" not in url
    in_archive = parts.path.casefold().startswith(FILING_PATH)
    return plain and in_archive and host_of(url) == FILING_HOST


def _value_ok(raw: str) -> bool:
    folded = raw.casefold()
    if any(mark in folded for mark in REDIRECT_MARKS) or any(c.isspace() for c in raw):
        return False
    decoded = unquote_plus(raw).casefold()
    if any(mark in decoded for mark in REDIRECT_MARKS) or any(c.isspace() for c in decoded):
        return False
    return not set(WORD.findall(decoded)) & REDIRECT_WORDS


def _official_query_ok(url: str) -> bool:
    parts = urlsplit(url)
    if parts.fragment or "#" in url:
        return False
    if not parts.query:
        return True
    pairs = [pair.partition("=") for pair in parts.query.split("&")]
    names = [unquote_plus(name).casefold() for name, _, _ in pairs]
    return all(n in OFFICIAL_PARAMS for n in names) and all(_value_ok(v) for _, _, v in pairs)


def world_tier(url: str) -> SourceTier | None:
    if fetch_allowed(url) and filing_host(url):
        return SourceTier.FILING if _archive_filing(url) else None
    if not _clean_https(url):
        return None
    host = host_of(url)
    if _on(host, OFFICIAL_DOMAINS):
        clean_path = not user_content_path(_path_only(url))
        return SourceTier.OFFICIAL if clean_path and _official_query_ok(url) else None
    if _on(host, WIRE_DOMAINS) and not user_content_path(url):
        return SourceTier.NEWS
    return None


def world_fetch_allowed(url: str) -> bool:
    return world_tier(url) is not None


def world_tier_problem(tier: SourceTier) -> str | None:
    return None if tier in WORLD_TIERS else f"tier {tier} is not a world source tier"


def figures_allowed(tier: SourceTier) -> bool:
    return tier in FIGURE_TIERS


def search_domains(tiers: Iterable[SourceTier]) -> tuple[str, ...]:
    return tuple(sorted({d for t in tiers for d in TIER_DOMAINS[t]}))


def _words(text: str) -> list[str]:
    return WORD.findall(normalise(text))


def _runs(words: list[str], size: int) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def _inside(needle: list[str], hay: list[str]) -> bool:
    return bool(needle) and any(
        hay[i : i + len(needle)] == needle for i in range(len(hay) - len(needle) + 1)
    )


def url_echoes(url: str, quote: str) -> bool:
    parts = urlsplit(url)
    quoted = _words(quote)
    tail = _words(unquote_plus(f"{parts.query} {parts.fragment}"))
    if _runs(quoted, ECHO_WORDS) & _runs(tail, ECHO_WORDS):
        return True
    return _inside(quoted, _words(unquote_plus(url)))


def world_screen(response: SearchResponse, request: SearchRequest) -> SearchResponse:
    kept, off_host, by_date = [], 0, 0
    for hit in response.hits:
        if world_tier(hit.url) is None:
            off_host += 1
        elif request.published_before is not None and not admissible(
            hit.published_at, request.published_before, request.strict_dates
        ):
            by_date += 1
        else:
            kept.append(hit)
    return response.model_copy(
        update={
            "hits": kept,
            "dropped_off_host": response.dropped_off_host + off_host,
            "dropped_by_date": response.dropped_by_date + by_date,
        }
    )


class WorldSearchService(SearchService):
    async def search(self, request: SearchRequest) -> SearchOutcome:
        measured, held = 0.0, 0.0
        failures: list[str] = []
        for index, provider in enumerate(self._providers):
            try:
                response = await self.attempt(provider, request)
            except SearchFailedError as error:
                measured += error.measured_usd
                held += error.held_usd
                failures.append(str(error))
                log.warning("search_failed", provider=provider.name, reason=str(error))
                continue
            screened = world_screen(response, request)
            outcome = SearchOutcome(screened, index > 0, measured + held + response.usage.cost_usd)
            log.info(
                "search",
                provider=provider.name,
                fell_back=outcome.fell_back,
                hits=len(screened.hits),
                dropped_off_host=screened.dropped_off_host,
                dropped_by_date=screened.dropped_by_date,
                cost_usd=outcome.cost_usd,
            )
            return outcome
        reason = "; ".join(failures) or "no provider is set up"
        raise SearchFailedError("every", reason, measured, held)


class PageReader(Protocol):
    async def read(self, url: str) -> ExtractedPage | None: ...


class ExtractReader:
    def __init__(self, service: SearchService) -> None:
        self._service = service

    async def read(self, url: str) -> ExtractedPage | None:
        read = await self._service.extract_page(url)
        return None if read is None else read.page
