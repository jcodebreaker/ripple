from datetime import date
from typing import Literal

from pydantic import Field

from ripple_contracts.enums import IvSource, ResearchMode
from ripple_contracts.models import (
    Document,
    Edge,
    Entity,
    Evidence,
    LedgerEntry,
    MarketState,
    Model,
)


class ErrorBody(Model):
    code: str
    message: str


class ErrorResponse(Model):
    error: ErrorBody


class Health(Model):
    status: Literal["ok"] = "ok"
    research_mode: ResearchMode
    pipeline_version: str
    contract_version: str
    entities: int
    edges: int
    prices_as_of: date | None
    search_provider: Literal["parallel", "anthropic", "off"]
    cost_cap_usd: float
    max_searches_per_agent: int
    judge_reserve_usd: float


class AppConfig(Model):
    research_mode: ResearchMode
    example_questions: list[str]
    universe_size: int
    iv_source: IvSource | None
    price_source: str | None
    killtest_verdict: str | None
    uses_fakes: bool


class EntityDetail(Model):
    entity: Entity
    state: MarketState | None
    edges: list[Edge]
    evidence: list[Evidence]


class RunCreate(Model):
    question: str = Field(default="", max_length=500)
    parent_run_id: str | None = None
    assumption_overrides: dict[str, str] = Field(default_factory=dict)


class RunCreated(Model):
    run_id: str


class Excerpt(Model):
    before: str
    quote: str
    after: str
    document: Document


class LedgerView(Model):
    chain_ok: bool
    entries: list[LedgerEntry]
