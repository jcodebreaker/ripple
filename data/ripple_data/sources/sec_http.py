from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import httpx
import structlog

from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.evidence import fetch_allowed
from ripple_contracts.settings import Settings
from ripple_data.errors import DisallowedUrlError, SourceBlockedError
from ripple_data.sources.clock import Clock
from ripple_data.sources.rate_limit import TokenBucket

RETRY_STATUSES = frozenset({429, 503})
MAX_RETRIES = 5
MAX_REDIRECTS = 5
BACKOFF_BASE_S = 1.0
MAX_RETRY_AFTER_S = 120.0
MAX_CONSECUTIVE_403 = 3
TIMEOUT_S = 60.0

log = structlog.get_logger("ripple_data.sec_http")


@dataclass(frozen=True)
class Fetched:
    url: str
    response: httpx.Response


def retry_after_s(response: httpx.Response, clock: Clock) -> float | None:
    header = response.headers.get("retry-after", "").strip()
    if not header:
        return None
    if header.isdigit():
        return min(float(header), MAX_RETRY_AFTER_S)
    try:
        moment = parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        return None
    return min(max(0.0, (moment - clock.now()).total_seconds()), MAX_RETRY_AFTER_S)


class PoliteHttp:
    def __init__(
        self, settings: Settings, clock: Clock, transport: httpx.AsyncBaseTransport | None
    ) -> None:
        self._clock = clock
        self._bucket = TokenBucket(settings.sec_max_rps, clock)
        self._http = httpx.AsyncClient(
            headers={"User-Agent": settings.sec_user_agent, "Accept-Encoding": "gzip, deflate"},
            transport=transport,
            timeout=TIMEOUT_S,
            follow_redirects=False,
        )
        self._forbidden = 0
        self.requests = 0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get(self, url: str) -> Fetched:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if not fetch_allowed(current):
                log.error("fetch_not_allowed", url=current, requested=url)
                raise DisallowedUrlError(f"{current} is outside the fetch allow-list")
            response = await self._with_retries(current)
            if not response.is_redirect:
                return Fetched(current, self._checked(current, response))
            location = response.headers.get("location", "").strip()
            if not location:
                raise ExternalSourceError(f"{current} redirected without a Location header")
            current = urljoin(current, location)
            log.info("fetch_redirect", requested=url, to=current)
        raise ExternalSourceError(f"{url} redirected more than {MAX_REDIRECTS} times")

    async def _with_retries(self, url: str) -> httpx.Response:
        for attempt in range(MAX_RETRIES + 1):
            response = await self._send(url)
            if response.status_code not in RETRY_STATUSES:
                return response
            if attempt == MAX_RETRIES:
                break
            hinted = retry_after_s(response, self._clock)
            wait = BACKOFF_BASE_S * 2**attempt if hinted is None else hinted
            log.warning("edgar_backoff", url=url, status=response.status_code, wait_s=wait)
            self._bucket.pause(wait)
        raise ExternalSourceError(f"{url} still rate limited after {MAX_RETRIES} retries")

    async def _send(self, url: str) -> httpx.Response:
        if self._forbidden >= MAX_CONSECUTIVE_403:
            raise SourceBlockedError("SEC refused three consecutive requests; stopping")
        await self._bucket.acquire()
        self.requests += 1
        try:
            return await self._http.get(url)
        except httpx.HTTPError as error:
            log.error("edgar_request_failed", url=url, error=str(error))
            raise ExternalSourceError(f"request to {url} failed: {error}") from error

    def _checked(self, url: str, response: httpx.Response) -> httpx.Response:
        if response.status_code == 403:
            self._forbidden += 1
            log.error("edgar_forbidden", url=url, consecutive=self._forbidden)
            raise ExternalSourceError(f"{url} returned 403")
        self._forbidden = 0
        if response.status_code >= 400:
            log.error("edgar_http_error", url=url, status=response.status_code)
            raise ExternalSourceError(f"{url} returned {response.status_code}")
        return response
