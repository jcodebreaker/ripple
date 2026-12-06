import json
from dataclasses import dataclass
from datetime import date

from ripple_contracts.search import MAX_QUERIES, SearchRequest, short_query
from ripple_research.backends.base import ToolOutcome
from ripple_research.errors import SearchFailedError
from ripple_research.search.service import SearchService

EXCERPTS_PER_HIT = 2
EXCERPT_CHARS = 600
LEADS_NOTE = (
    "Search results are leads only. Excerpts are not evidence: return the URL as a lead "
    "and Ripple will fetch and check the page itself."
)


@dataclass(frozen=True)
class SearchScope:
    objective: str
    include_domains: tuple[str, ...]
    after_date: date | None
    published_before: date | None
    strict: bool


class AgentSearch:
    def __init__(self, service: SearchService, scope: SearchScope, max_searches: int) -> None:
        self._service = service
        self._scope = scope
        self._left = max_searches
        self._seen: set[str] = set()

    def request(self, queries: list[str]) -> SearchRequest:
        scope = self._scope
        return SearchRequest(
            objective=scope.objective,
            queries=[short_query(q) for q in queries[:MAX_QUERIES]],
            include_domains=list(scope.include_domains),
            after_date=scope.after_date,
            published_before=scope.published_before,
            strict_dates=scope.strict,
        )

    async def run(self, queries: list[str]) -> ToolOutcome:
        cleaned = [q.strip() for q in queries if q.strip()]
        if not cleaned:
            return ToolOutcome("web_search needs at least one query.", False, True)
        if self._left <= 0:
            return ToolOutcome("The web search limit for this agent is reached.", False, True)
        self._left -= 1
        try:
            outcome = await self._service.search(self.request(cleaned))
        except SearchFailedError as error:
            return ToolOutcome(f"web_search failed: {error}", False, True, error.spent_usd)
        hits = outcome.response.hits
        fresh = [h.url not in self._seen for h in hits]
        self._seen.update(h.url for h in hits)
        payload = {
            "note": LEADS_NOTE,
            "results": [
                {
                    "url": h.url,
                    "title": h.title,
                    "published_at": str(h.published_at) if h.published_at else None,
                    "excerpts": [e[:EXCERPT_CHARS] for e in h.excerpts[:EXCERPTS_PER_HIT]],
                }
                for h in hits
            ],
            "dropped": outcome.response.dropped_off_host + outcome.response.dropped_by_date,
        }
        return ToolOutcome(json.dumps(payload), any(fresh), cost_usd=outcome.cost_usd)
