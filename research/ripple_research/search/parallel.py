import asyncio

import httpx2
import structlog
from pydantic import JsonValue, SecretStr

from ripple_contracts.search import ExtractResponse, SearchRequest, SearchResponse
from ripple_research.errors import SearchFailedError
from ripple_research.search.parallel_wire import (
    NAME,
    extract_body,
    extract_price,
    parse_extract,
    parse_search,
    search_body,
    search_price,
)

log = structlog.get_logger("ripple_research.search.parallel")
BASE_URL = "https://api.parallel.ai"
SEARCH_PATH = "/v1/search"
EXTRACT_PATH = "/v1/extract"
MAX_EXTRACT_URLS = 20
TIMEOUT_S = 20.0
RETRIES = 2
RETRY_DELAY_S = 1.0
MAX_RETRY_WAIT_S = 10.0
TOO_MANY = 429
NEVER_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)
SERVER_ERROR = 500
REASONS = {
    401: "the API key was refused",
    402: "the account has no credit left",
    403: "access was denied",
    422: "the request was rejected as invalid",
    TOO_MANY: "rate limited",
}


def retryable(status: int) -> bool:
    return status == TOO_MANY or status >= SERVER_ERROR


def wait_s(response: httpx2.Response, tried: int, base: float) -> float:
    try:
        asked = float(response.headers.get("retry-after", ""))
    except ValueError:
        asked = base * 2.0 ** (tried - 1)
    return min(max(0.0, asked), MAX_RETRY_WAIT_S)


class ParallelSearch:
    name = NAME

    def __init__(
        self,
        api_key: SecretStr,
        mode: str = "basic",
        http: httpx2.AsyncClient | None = None,
        retry_delay_s: float = RETRY_DELAY_S,
    ) -> None:
        self._key = api_key
        self._mode = mode
        self._http = http or httpx2.AsyncClient(timeout=TIMEOUT_S)
        self._delay = retry_delay_s

    def search_ceiling_usd(self, request: SearchRequest) -> float:
        return search_price(self._mode, request.max_results)

    def extract_ceiling_usd(self, n_urls: int) -> float:
        return extract_price(min(n_urls, MAX_EXTRACT_URLS))

    async def search(self, request: SearchRequest) -> SearchResponse:
        body = search_body(request, self._mode)
        raw = await self._post(SEARCH_PATH, body, self.search_ceiling_usd(request))
        response, mismatch = parse_search(raw.content, request, self._mode)
        if mismatch:
            log.warning("parallel_usage_mismatch", search_id=response.provider_ref)
        return response

    async def extract(self, urls: list[str]) -> ExtractResponse:
        chosen = urls[:MAX_EXTRACT_URLS]
        raw = await self._post(EXTRACT_PATH, extract_body(chosen), extract_price(len(chosen)))
        return parse_extract(raw.content, chosen)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _post(self, path: str, body: dict[str, JsonValue], ceiling: float) -> httpx2.Response:
        headers = {"x-api-key": self._key.get_secret_value()}
        tried = 0
        while True:
            try:
                response = await self._http.post(BASE_URL + path, json=body, headers=headers)
            except httpx2.HTTPError as error:
                held = 0.0 if isinstance(error, NEVER_SENT) else ceiling
                raise SearchFailedError(NAME, type(error).__name__, held_usd=held) from error
            if response.is_success:
                return response
            tried += 1
            if not retryable(response.status_code) or tried > RETRIES:
                reason = REASONS.get(response.status_code, f"HTTP {response.status_code}")
                raise SearchFailedError(NAME, reason)
            await asyncio.sleep(wait_s(response, tried, self._delay))
