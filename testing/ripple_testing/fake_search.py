from ripple_contracts.search import (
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
    ) -> None:
        self.name = name
        self.hits = list(hits or [])
        self.fail = fail
        self.price_usd = price_usd
        self.spent_on_failure_usd = spent_on_failure_usd
        self.requests: list[SearchRequest] = []
        self.closed = False

    def search_ceiling_usd(self, request: SearchRequest) -> float:
        return self.price_usd

    def extract_ceiling_usd(self, n_urls: int) -> float:
        return 0.0

    async def search(self, request: SearchRequest) -> SearchResponse:
        self.requests.append(request)
        if self.fail:
            spent = self.spent_on_failure_usd
            raise SearchFailedError(self.name, "scripted failure", measured_usd=spent)
        usage = SearchUsage(provider=self.name, searches=1, cost_usd=self.price_usd)
        return SearchResponse(hits=list(self.hits), usage=usage, provider_ref="fake")

    async def extract(self, urls: list[str]) -> ExtractResponse:
        return ExtractResponse(
            pages=[], failed_urls=list(urls), usage=SearchUsage(provider=self.name)
        )

    async def aclose(self) -> None:
        self.closed = True
