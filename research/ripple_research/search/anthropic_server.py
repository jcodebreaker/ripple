from datetime import date, datetime

import anthropic
from anthropic.types.beta import (
    BetaContentBlock,
    BetaMessage,
    BetaWebSearchTool20260209Param,
)

from ripple_contracts.search import (
    ExtractResponse,
    SearchHit,
    SearchRequest,
    SearchResponse,
    SearchUsage,
)
from ripple_research.backends.charging import never_sent
from ripple_research.backends.live import message_cost
from ripple_research.backends.pricing import call_ceiling_usd
from ripple_research.errors import SearchFailedError
from ripple_research.roles import SONNET

NAME = "anthropic"
MAX_TOKENS = 2000
SYSTEM = (
    "You run exactly one web search for the queries you are given and then stop. "
    "Combine the queries into one search. Do not answer or summarise; reply with one word: done."
)
PAGE_AGE_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%d %B %Y")


def prompt_for(request: SearchRequest) -> str:
    return f"Objective: {request.objective}\nQueries:\n" + "\n".join(
        f"- {q}" for q in request.queries
    )


def tool_for(request: SearchRequest) -> BetaWebSearchTool20260209Param:
    tool: BetaWebSearchTool20260209Param = {
        "type": "web_search_20260209",
        "name": "web_search",
        "max_uses": 1,
    }
    if request.include_domains:
        tool["allowed_domains"] = list(request.include_domains)
    return tool


def page_date(page_age: str | None) -> date | None:
    for layout in PAGE_AGE_FORMATS:
        try:
            return datetime.strptime((page_age or "").strip(), layout).date()
        except ValueError:
            continue
    return None


def cited(blocks: list[BetaContentBlock]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for block in blocks:
        if block.type != "text":
            continue
        for citation in block.citations or []:
            if citation.type == "web_search_result_location":
                found.setdefault(citation.url, []).append(citation.cited_text)
    return found


def read_hits(message: BetaMessage) -> tuple[list[SearchHit], list[str]]:
    excerpts = cited(message.content)
    hits: list[SearchHit] = []
    failures: list[str] = []
    for block in message.content:
        if block.type != "web_search_tool_result":
            continue
        if not isinstance(block.content, list):
            failures.append(str(block.content.error_code))
            continue
        hits.extend(
            SearchHit(
                url=r.url,
                title=r.title,
                published_at=page_date(r.page_age),
                excerpts=excerpts.get(r.url, []),
            )
            for r in block.content
        )
    return hits, failures


class AnthropicServerSearch:
    name = NAME

    def __init__(self, client: anthropic.AsyncAnthropic) -> None:
        self._client = client.with_options(max_retries=0)

    def search_ceiling_usd(self, request: SearchRequest) -> float:
        chars = len(SYSTEM) + len(prompt_for(request)) + len(str(tool_for(request)))
        return call_ceiling_usd(chars, MAX_TOKENS, 1, [SONNET])

    def extract_ceiling_usd(self, n_urls: int) -> float:
        return 0.0

    async def search(self, request: SearchRequest) -> SearchResponse:
        try:
            message = await self._client.beta.messages.create(
                model=SONNET,
                max_tokens=MAX_TOKENS,
                system=[{"type": "text", "text": SYSTEM}],
                messages=[{"role": "user", "content": prompt_for(request)}],
                output_config={"effort": "low"},
                tools=[tool_for(request)],
            )
        except anthropic.APIError as error:
            sent = not isinstance(error, anthropic.APIStatusError) and not never_sent(error)
            held = self.search_ceiling_usd(request) if sent else 0.0
            raise SearchFailedError(NAME, type(error).__name__, held_usd=held) from error
        cost, _ = message_cost(message, SONNET)
        hits, failures = read_hits(message)
        if failures and not hits:
            raise SearchFailedError(NAME, ", ".join(failures), measured_usd=cost)
        usage = SearchUsage(provider=NAME, searches=1, model_cost_usd=cost, cost_usd=cost)
        return SearchResponse(hits=hits, usage=usage, provider_ref=message.id)

    async def extract(self, urls: list[str]) -> ExtractResponse:
        return ExtractResponse(pages=[], failed_urls=list(urls), usage=SearchUsage(provider=NAME))

    async def aclose(self) -> None:
        await self._client.close()
