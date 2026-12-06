import json
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Response

from ripple_app.api.deps import ServicesDep
from ripple_app.api.models import AppConfig, Health
from ripple_app.container import EXAMPLE_QUESTIONS
from ripple_app.errors import ApiError
from ripple_contracts.enums import ResearchMode
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import CONTRACT_VERSION, PIPELINE_VERSION, MarketState
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.settings import Settings

router = APIRouter(prefix="/api")
KILLTEST_FILE = "kill_test.json"


def _states(kb: KnowledgeBase) -> list[MarketState]:
    ids = [e.entity_id for e in kb.list_entities()]
    try:
        return kb.market_state(ids)
    except NotFoundError:
        return []


def _prices_as_of(states: list[MarketState]) -> date | None:
    return max((s.as_of for s in states), default=None)


def killtest_verdict(reports_dir: Path) -> str | None:
    path = reports_dir / KILLTEST_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    verdict = data.get("verdict") if isinstance(data, dict) else None
    return verdict if isinstance(verdict, str) else None


type ProviderName = Literal["parallel", "anthropic", "off"]


def search_provider(settings: Settings, mode: ResearchMode) -> ProviderName:
    if mode is ResearchMode.OFFLINE or settings.search_provider == "off":
        return "off"
    key = settings.parallel_api_key
    ready = {
        "parallel": key is not None and bool(key.get_secret_value().strip()),
        "anthropic": mode is ResearchMode.LIVE,
    }
    first = settings.search_provider
    if first == "auto":
        first = "parallel" if ready["parallel"] else "anthropic"
    order: list[ProviderName] = ["parallel", "anthropic"]
    order.sort(key=lambda name: name != first)
    return next((name for name in order if ready[name]), "off")


@router.get("/health")
async def health(services: ServicesDep) -> Health:
    kb, settings = services.container.kb, services.container.settings
    entities = kb.list_entities()
    edges = kb.edges_between([e.entity_id for e in entities])
    return Health(
        research_mode=services.container.research_mode,
        pipeline_version=PIPELINE_VERSION,
        contract_version=CONTRACT_VERSION,
        entities=len(entities),
        edges=len(edges),
        prices_as_of=_prices_as_of(_states(kb)),
        search_provider=search_provider(settings, services.container.research_mode),
        cost_cap_usd=settings.cost_cap_usd,
        max_searches_per_agent=settings.max_searches_per_agent,
        judge_reserve_usd=settings.judge_reserve_usd,
    )


@router.get("/config")
async def config(services: ServicesDep) -> AppConfig:
    container = services.container
    states = _states(container.kb)
    first = states[0] if states else None
    return AppConfig(
        research_mode=container.research_mode,
        example_questions=list(EXAMPLE_QUESTIONS),
        universe_size=len(container.kb.list_entities()),
        iv_source=None if first is None else first.iv_source,
        price_source=None if first is None else first.price_source,
        killtest_verdict=killtest_verdict(container.reports_dir),
        uses_fakes=container.uses_fakes,
    )


@router.get("/killtest")
def killtest(services: ServicesDep) -> Response:
    path = services.container.reports_dir / KILLTEST_FILE
    if not path.is_file():
        raise ApiError(404, "not_found", "The kill test has not been run yet.")
    return Response(content=path.read_bytes(), media_type="application/json")
