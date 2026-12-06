from datetime import date

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from ripple_contracts.search import (
    ExtractedPage,
    ExtractResponse,
    SearchHit,
    SearchRequest,
    SearchResponse,
    SearchUsage,
    short_query,
)
from ripple_research.backends.pricing import (
    PARALLEL_EXTRA_RESULT_USD,
    PARALLEL_EXTRACT_URL_USD,
    PARALLEL_INCLUDED_RESULTS,
    PARALLEL_SEARCH_USD,
)
from ripple_research.errors import SearchFailedError

NAME = "parallel"
MAX_CHARS_TOTAL = 6000
SEARCH_SKU = "sku_search"


class Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class UsageItem(Wire):
    name: str
    count: int


class WireResult(Wire):
    url: str
    title: str | None = None
    publish_date: str | None = None
    excerpts: list[str] = []


class WireSearch(Wire):
    search_id: str
    results: list[WireResult]
    usage: list[UsageItem] | None = None


class WireExtractResult(Wire):
    url: str
    title: str | None = None
    publish_date: str | None = None
    full_content: str | None = None


class WireExtract(Wire):
    extract_id: str
    results: list[WireExtractResult]


def search_body(request: SearchRequest, mode: str) -> dict[str, JsonValue]:
    policy: dict[str, JsonValue] = {}
    if request.include_domains:
        policy["include_domains"] = list(request.include_domains)
    if request.after_date is not None:
        policy["after_date"] = request.after_date.isoformat()
    settings: dict[str, JsonValue] = {"max_results": request.max_results}
    if policy:
        settings["source_policy"] = policy
    return {
        "objective": request.objective,
        "search_queries": [short_query(q) for q in request.queries],
        "mode": mode,
        "max_chars_total": MAX_CHARS_TOTAL,
        "advanced_settings": settings,
    }


def extract_body(urls: list[str]) -> dict[str, JsonValue]:
    return {"urls": list(urls), "advanced_settings": {"full_content": True}}


def search_price(mode: str, max_results: int) -> float:
    extra = max(0, max_results - PARALLEL_INCLUDED_RESULTS)
    return PARALLEL_SEARCH_USD[mode] + extra * PARALLEL_EXTRA_RESULT_USD


def extract_price(n_urls: int) -> float:
    return n_urls * PARALLEL_EXTRACT_URL_USD


def billed_searches(usage: list[UsageItem] | None) -> int:
    counted = sum(item.count for item in usage or [] if item.name == SEARCH_SKU)
    return max(1, counted)


def unexpected_usage(usage: list[UsageItem] | None) -> bool:
    return [(i.name, i.count) for i in usage or []] not in ([], [(SEARCH_SKU, 1)])


def parse_date(raw: str | None) -> date | None:
    if raw is None:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def parse_search(raw: bytes, request: SearchRequest, mode: str) -> tuple[SearchResponse, bool]:
    try:
        wire = WireSearch.model_validate_json(raw)
    except ValidationError as error:
        held = search_price(mode, request.max_results)
        reason = "the response did not fit the search schema"
        raise SearchFailedError(NAME, reason, held_usd=held) from error
    hits = [
        SearchHit(
            url=r.url, title=r.title, published_at=parse_date(r.publish_date), excerpts=r.excerpts
        )
        for r in wire.results
    ]
    searches = billed_searches(wire.usage)
    usage = SearchUsage(
        provider=NAME,
        searches=searches,
        cost_usd=searches * search_price(mode, request.max_results),
    )
    response = SearchResponse(hits=hits, usage=usage, provider_ref=wire.search_id)
    return response, unexpected_usage(wire.usage)


def parse_extract(raw: bytes, urls: list[str]) -> ExtractResponse:
    try:
        wire = WireExtract.model_validate_json(raw)
    except ValidationError as error:
        reason = "the response did not fit the extract schema"
        raise SearchFailedError(NAME, reason, held_usd=extract_price(len(urls))) from error
    pages = [
        ExtractedPage(
            url=r.url, title=r.title, published_at=parse_date(r.publish_date), text=r.full_content
        )
        for r in wire.results
        if r.full_content
    ]
    read = {p.url for p in pages}
    failed = [u for u in urls if u not in read]
    usage = SearchUsage(provider=NAME, extracted_urls=len(urls), cost_usd=extract_price(len(urls)))
    return ExtractResponse(pages=pages, failed_urls=failed, usage=usage)
