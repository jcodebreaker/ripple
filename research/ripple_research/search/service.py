from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import anthropic
import structlog

from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.protocols import SearchProvider
from ripple_contracts.search import ExtractedPage, SearchRequest, SearchResponse, screen
from ripple_contracts.settings import Settings
from ripple_research.backends.budget import RunBudget
from ripple_research.errors import CallOverBudgetError, SearchFailedError
from ripple_research.search.anthropic_server import AnthropicServerSearch
from ripple_research.search.parallel import ParallelSearch

log = structlog.get_logger("ripple_research.search")
MAX_ATTEMPTS = 2
type SearchFactory = Callable[[], list[SearchProvider]]
type ClientFactory = Callable[[], anthropic.AsyncAnthropic]
type Probe = Callable[[], bool]


@dataclass(frozen=True)
class SearchOutcome:
    response: SearchResponse
    fell_back: bool
    cost_usd: float


@dataclass(frozen=True)
class PageRead:
    page: ExtractedPage | None
    provider: str
    cost_usd: float


def provider_order(settings: Settings, parallel_ready: bool, anthropic_ready: bool) -> list[str]:
    ready = {"parallel": parallel_ready, "anthropic": anthropic_ready}
    if settings.search_provider == "off":
        return []
    first = settings.search_provider
    if first == "auto":
        first = "parallel" if parallel_ready else "anthropic"
    order = [first, *(name for name in ("parallel", "anthropic") if name != first)]
    return [name for name in order if ready[name]]


def choose_providers(
    settings: Settings, credentials: Probe, client_factory: ClientFactory
) -> list[SearchProvider]:
    key = settings.parallel_api_key
    parallel_ready = key is not None and bool(key.get_secret_value().strip())
    providers: list[SearchProvider] = []
    if settings.search_provider == "parallel" and not parallel_ready:
        log.warning("search_provider_without_key", provider="parallel")
    for name in provider_order(settings, parallel_ready, credentials()):
        if name == "parallel" and key is not None:
            providers.append(ParallelSearch(key, settings.search_mode))
        elif name == "anthropic":
            providers.append(AnthropicServerSearch(client_factory()))
    return providers


class SearchService:
    def __init__(self, providers: Sequence[SearchProvider], budget: RunBudget) -> None:
        self._providers = list(providers)[:MAX_ATTEMPTS]
        self._budget = budget
        self._reader = next((p for p in self._providers if p.extract_ceiling_usd(1) > 0), None)

    @property
    def available(self) -> bool:
        return bool(self._providers)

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
            screened = screen(response, request)
            cost = measured + held + response.usage.cost_usd
            outcome = SearchOutcome(screened, index > 0, cost)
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

    async def attempt(self, provider: SearchProvider, request: SearchRequest) -> SearchResponse:
        return await self._booked(
            provider.search_ceiling_usd(request),
            lambda: provider.search(request),
            lambda response: response.usage.cost_usd,
        )

    async def extract_page(self, url: str) -> PageRead | None:
        provider = self._reader
        if provider is None:
            return None
        try:
            response = await self._booked(
                provider.extract_ceiling_usd(1),
                lambda: provider.extract([url]),
                lambda response: response.usage.cost_usd,
            )
        except SearchFailedError as error:
            log.warning("extract_failed", provider=provider.name, reason=str(error))
            return PageRead(None, provider.name, error.spent_usd)
        except (BudgetExceeded, CallOverBudgetError) as error:
            log.info("extract_skipped", provider=provider.name, reason=str(error))
            return None
        page = next((p for p in response.pages if p.url == url and p.text.strip()), None)
        log.info("extract", provider=provider.name, read=page is not None)
        return PageRead(page, provider.name, response.usage.cost_usd)

    async def _booked[T](
        self, ceiling: float, call: Callable[[], Awaitable[T]], cost: Callable[[T], float]
    ) -> T:
        await self._budget.reserve(ceiling)
        try:
            result = await call()
        except SearchFailedError as error:
            self._budget.release(ceiling, error.measured_usd, held=error.held_usd)
            raise
        except BaseException:
            self._budget.release(ceiling, held=ceiling)
            raise
        self._budget.release(ceiling, cost(result))
        return result

    async def aclose(self) -> None:
        await close_all(self._providers)


async def close_all(providers: Sequence[SearchProvider]) -> None:
    if not providers:
        return
    try:
        await providers[0].aclose()
    finally:
        await close_all(providers[1:])
