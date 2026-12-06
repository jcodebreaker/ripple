from ripple_contracts.search import (
    ExtractedPage,
    ExtractResponse,
    SearchHit,
    SearchRequest,
    SearchResponse,
    SearchUsage,
)
from ripple_research.errors import SearchFailedError

FAKE_SEARCH_USD = 0.005


class FakeSearchProvider:
    def __init__(
        self,
        name: str,
        hits: list[SearchHit] | None = None,
        fail: bool = False,
        price_usd: float = FAKE_SEARCH_USD,
        spent_on_failure_usd: float = 0.0,
        pages: list[ExtractedPage] | None = None,
        extract_price_usd: float = 0.0,
    ) -> None:
        self.name = name
        self.hits = list(hits or [])
        self.fail = fail
        self.price_usd = price_usd
        self.spent_on_failure_usd = spent_on_failure_usd
        self.pages = {p.url: p for p in pages or []}
        self.extract_price_usd = extract_price_usd
        self.requests: list[SearchRequest] = []
        self.extracted: list[list[str]] = []
        self.closed = False

    def search_ceiling_usd(self, request: SearchRequest) -> float:
        return self.price_usd

    def extract_ceiling_usd(self, n_urls: int) -> float:
        return self.extract_price_usd * n_urls

    async def search(self, request: SearchRequest) -> SearchResponse:
        self.requests.append(request)
        if self.fail:
            spent = self.spent_on_failure_usd
            raise SearchFailedError(self.name, "scripted failure", measured_usd=spent)
        usage = SearchUsage(provider=self.name, searches=1, cost_usd=self.price_usd)
        return SearchResponse(hits=list(self.hits), usage=usage, provider_ref="fake")

    async def extract(self, urls: list[str]) -> ExtractResponse:
        self.extracted.append(list(urls))
        usage = SearchUsage(
            provider=self.name,
            extracted_urls=len(urls),
            cost_usd=self.extract_ceiling_usd(len(urls)),
        )
        return ExtractResponse(
            pages=[self.pages[u] for u in urls if u in self.pages],
            failed_urls=[u for u in urls if u not in self.pages],
            usage=usage,
        )

    async def aclose(self) -> None:
        self.closed = True
