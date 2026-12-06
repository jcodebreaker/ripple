import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

import structlog

from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.models import Model
from ripple_contracts.protocols import SearchProvider
from ripple_contracts.search import SearchRequest, admit_hit
from ripple_contracts.settings import Settings
from ripple_research.backends.budget import RunBudget
from ripple_research.bakeoff.questions import BakeoffQuestion
from ripple_research.clock import Clock
from ripple_research.errors import CallOverBudgetError, SearchFailedError
from ripple_research.run.mode import anthropic_credentials_present
from ripple_research.run.setup import default_client
from ripple_research.search.service import SearchService, choose_providers, close_all

log = structlog.get_logger("ripple_research.bakeoff")


class ProviderResult(Model):
    provider: str
    questions: int
    searched: int
    failed: int
    hits: int
    admitted: int
    dropped_off_host: int
    dropped_late: int
    admitted_undated: int
    questions_with_admitted_hit: int
    admitted_hit_rate: float
    cost_usd: float
    cost_per_search_usd: float
    cost_per_admitted_hit_usd: float | None
    median_latency_s: float
    max_latency_s: float
    stopped: str | None = None


class BakeoffReport(Model):
    as_of: date
    questions: int
    providers: list[ProviderResult]


@dataclass
class Tally:
    searched: int = 0
    failed: int = 0
    covered: int = 0
    undated: int = 0
    cost_usd: float = 0.0
    verdicts: Counter[str] = field(default_factory=Counter)
    latencies: list[float] = field(default_factory=list)
    stopped: str | None = None


def request_for(question: BakeoffQuestion, as_of: date) -> SearchRequest:
    return SearchRequest(
        objective=question.objective,
        queries=list(question.queries),
        include_domains=list(question.include_domains),
        published_before=as_of,
        strict_dates=False,
    )


def summary(name: str, questions: int, tally: Tally) -> ProviderResult:
    hits = sum(tally.verdicts.values())
    admitted = tally.verdicts["ok"]
    attempts = tally.searched + tally.failed
    return ProviderResult(
        provider=name,
        questions=questions,
        searched=tally.searched,
        failed=tally.failed,
        hits=hits,
        admitted=admitted,
        dropped_off_host=tally.verdicts["off_host"],
        dropped_late=tally.verdicts["late"],
        admitted_undated=tally.undated,
        questions_with_admitted_hit=tally.covered,
        admitted_hit_rate=admitted / hits if hits else 0.0,
        cost_usd=tally.cost_usd,
        cost_per_search_usd=tally.cost_usd / attempts if attempts else 0.0,
        cost_per_admitted_hit_usd=tally.cost_usd / admitted if admitted else None,
        median_latency_s=statistics.median(tally.latencies) if tally.latencies else 0.0,
        max_latency_s=max(tally.latencies, default=0.0),
        stopped=tally.stopped,
    )


async def one_search(
    service: SearchService, provider: SearchProvider, request: SearchRequest, tally: Tally
) -> None:
    try:
        response = await service.attempt(provider, request)
    except SearchFailedError as error:
        tally.failed += 1
        tally.cost_usd += error.spent_usd
        log.warning("bakeoff_search_failed", provider=provider.name, reason=str(error))
        return
    verdicts = [admit_hit(hit, request) for hit in response.hits]
    tally.searched += 1
    tally.cost_usd += response.usage.cost_usd
    tally.verdicts.update(verdicts)
    tally.covered += "ok" in verdicts
    tally.undated += sum(
        v == "ok" and h.published_at is None for h, v in zip(response.hits, verdicts, strict=True)
    )


async def run_provider(
    provider: SearchProvider,
    questions: Sequence[BakeoffQuestion],
    cap_usd: float,
    clock: Clock,
    as_of: date,
) -> ProviderResult:
    service = SearchService([provider], RunBudget(cap_usd))
    tally = Tally()
    for question in questions:
        started = clock.monotonic()
        try:
            await one_search(service, provider, request_for(question, as_of), tally)
        except (BudgetExceeded, CallOverBudgetError) as error:
            tally.stopped = str(error)
            break
        tally.latencies.append(clock.monotonic() - started)
    return summary(provider.name, len(questions), tally)


async def run_bakeoff(
    questions: Sequence[BakeoffQuestion],
    providers: Sequence[SearchProvider],
    cap_usd: float,
    clock: Clock,
) -> BakeoffReport:
    as_of = clock.now().date()
    try:
        results = [await run_provider(p, questions, cap_usd, clock, as_of) for p in providers]
    finally:
        await close_all(providers)
    return BakeoffReport(as_of=as_of, questions=len(questions), providers=results)


def configured_providers(settings: Settings) -> list[SearchProvider]:
    return choose_providers(settings, anthropic_credentials_present, default_client)
