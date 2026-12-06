from datetime import date
from typing import Literal

from pydantic import Field

from ripple_contracts.evidence import fetch_allowed
from ripple_contracts.models import Model

type Admission = Literal["ok", "off_host", "late", "undated"]
MAX_QUERIES = 3
MAX_RESULTS = 10
MAX_QUERY_WORDS = 12


def short_query(query: str) -> str:
    return " ".join(query.split()[:MAX_QUERY_WORDS])


class SearchRequest(Model):
    objective: str
    queries: list[str] = Field(min_length=1, max_length=MAX_QUERIES)
    include_domains: list[str] = Field(default_factory=list)
    after_date: date | None = None
    published_before: date | None = None
    strict_dates: bool = False
    max_results: int = Field(default=MAX_RESULTS, ge=1, le=MAX_RESULTS)


class SearchHit(Model):
    url: str
    title: str | None = None
    published_at: date | None = None
    excerpts: list[str] = Field(default_factory=list)


class SearchUsage(Model):
    provider: str
    searches: int = 0
    extra_results: int = 0
    extracted_urls: int = 0
    model_cost_usd: float = 0.0
    cost_usd: float = 0.0


class SearchResponse(Model):
    hits: list[SearchHit]
    dropped_off_host: int = 0
    dropped_by_date: int = 0
    usage: SearchUsage
    provider_ref: str | None = None


class ExtractedPage(Model):
    url: str
    title: str | None = None
    published_at: date | None = None
    text: str


class ExtractResponse(Model):
    pages: list[ExtractedPage]
    failed_urls: list[str]
    usage: SearchUsage


def admissible(published_at: date | None, as_of: date, strict: bool) -> bool:
    if published_at is None:
        return not strict
    return published_at <= as_of


def admit_hit(hit: SearchHit, request: SearchRequest) -> Admission:
    if not fetch_allowed(hit.url):
        return "off_host"
    if request.published_before is None:
        return "ok"
    if admissible(hit.published_at, request.published_before, request.strict_dates):
        return "ok"
    return "undated" if hit.published_at is None else "late"


def screen(response: SearchResponse, request: SearchRequest) -> SearchResponse:
    verdicts = [(hit, admit_hit(hit, request)) for hit in response.hits]
    return response.model_copy(
        update={
            "hits": [hit for hit, verdict in verdicts if verdict == "ok"],
            "dropped_off_host": response.dropped_off_host
            + sum(verdict == "off_host" for _, verdict in verdicts),
            "dropped_by_date": response.dropped_by_date
            + sum(verdict in ("late", "undated") for _, verdict in verdicts),
        }
    )
