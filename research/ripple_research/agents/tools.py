import json
from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from ripple_contracts.enums import ShockClass
from ripple_contracts.errors import RippleError
from ripple_contracts.evidence import find_span
from ripple_contracts.models import Entity, Model
from ripple_contracts.protocols import FilingSource, KnowledgeBase
from ripple_research.backends.base import ToolOutcome, ToolSpec
from ripple_research.search.agent_search import AgentSearch
from ripple_research.state.documents import DocumentStore
from ripple_research.state.queries import QueryLedger, query_key
from ripple_research.text.names import resolve_name
from ripple_research.verify.as_of import AsOfCut

FETCH_WINDOW_CHARS = 3000
FETCH_WINDOWS = 3
SEARCH_LIMIT = 8


class EdgarSearchInput(Model):
    query: str
    forms: list[str]
    company: str


class EdgarFetchInput(Model):
    url: str
    find: str


class KbLookupInput(Model):
    entity: str
    counterparty: str


class EventDbInput(Model):
    shock_class: ShockClass


class WebSearchInput(Model):
    queries: list[str]


SPECS = {
    "edgar_search": ToolSpec(
        "edgar_search", "Search SEC EDGAR full text for filings.", EdgarSearchInput
    ),
    "edgar_fetch": ToolSpec(
        "edgar_fetch", "Read up to three passages of a filing around a phrase.", EdgarFetchInput
    ),
    "kb_lookup": ToolSpec(
        "kb_lookup", "Current links and evidence quotes between two companies.", KbLookupInput
    ),
    "event_db_query": ToolSpec(
        "event_db_query", "Past events of a shock class already in the database.", EventDbInput
    ),
    "web_search": ToolSpec(
        "web_search",
        "Search the web with one to three short keyword queries. Results are leads to return, "
        "limited to SEC filings and the covered companies' own sites.",
        WebSearchInput,
    ),
}


def windows_around(text: str, find: str) -> list[str]:
    folded, needle = text.casefold(), find.casefold().strip()
    starts: list[int] = []
    position = folded.find(needle) if needle else -1
    while position >= 0 and len(starts) < FETCH_WINDOWS:
        starts.append(max(0, position - FETCH_WINDOW_CHARS // 2))
        position = folded.find(needle, starts[-1] + FETCH_WINDOW_CHARS)
    if not starts:
        span = find_span(text, find) if needle else None
        starts = [max(0, span[0] - FETCH_WINDOW_CHARS // 2)] if span else [0]
    return [text[s : s + FETCH_WINDOW_CHARS] for s in starts]


class ResearchTools:
    def __init__(
        self,
        names: Sequence[str],
        filings: FilingSource,
        kb: KnowledgeBase,
        documents: DocumentStore,
        ledger: QueryLedger,
        web: AgentSearch | None = None,
        cut: AsOfCut | None = None,
    ) -> None:
        offered = [n for n in names if n in SPECS]
        self._names = [n for n in offered if n != "web_search" or web is not None]
        self._web = web
        self._cut = cut
        self._filings = filings
        self._kb = kb
        self._documents = documents
        self._ledger = ledger
        self._seen: set[str] = set()

    def specs(self) -> list[ToolSpec]:
        return [SPECS[n] for n in self._names]

    def _lead(self, key: str) -> bool:
        fresh = key not in self._seen
        self._seen.add(key)
        return fresh

    async def execute(self, name: str, arguments: dict[str, object]) -> ToolOutcome:
        if name not in self._names:
            return ToolOutcome(f"Unknown tool {name}.", False, True)
        try:
            parsed = SPECS[name].input_model.model_validate(arguments)
            return await self._dispatch(parsed)
        except ValidationError:
            return ToolOutcome(f"The input for {name} does not fit its schema.", False, True)
        except RippleError as error:
            return ToolOutcome(f"{name} failed: {error}", False, True)

    async def _dispatch(self, parsed: BaseModel) -> ToolOutcome:
        if isinstance(parsed, EdgarSearchInput):
            return await self._search(parsed)
        if isinstance(parsed, EdgarFetchInput):
            return await self._fetch(parsed)
        if isinstance(parsed, KbLookupInput):
            return self._lookup(parsed)
        if isinstance(parsed, EventDbInput):
            return self._events(parsed)
        if isinstance(parsed, WebSearchInput) and self._web is not None:
            return await self._web.run(parsed.queries)
        return ToolOutcome("Unsupported tool input.", False, True)

    def _ciks(self, company: str) -> list[str]:
        found = resolve_name(company, self._kb.list_entities())
        return [e.cik for e in found if e.cik]

    async def _search(self, args: EdgarSearchInput) -> ToolOutcome:
        key = query_key(args.query, args.forms, args.company)
        ciks = self._ciks(args.company)
        hits, _ = await self._ledger.search(
            key, lambda: self._filings.search(args.query, args.forms, ciks, SEARCH_LIMIT)
        )
        fresh = [self._lead(h.url) for h in hits]
        payload = [h.model_dump(mode="json") for h in hits]
        return ToolOutcome(json.dumps(payload), any(fresh))

    async def _fetch(self, args: EdgarFetchInput) -> ToolOutcome:
        cut = self._cut
        page = await self._documents.read(args.url, as_of=cut.as_of if cut else None)
        document = page.document
        if cut is not None:
            late = cut.refusal(document, await self._documents.filing_meta(document))
            if late is not None:
                return ToolOutcome(f"edgar_fetch refused: {late}.", False, True, page.cost_usd)
        fresh = self._lead(args.url)
        payload = {
            "url": document.url,
            "title": document.title,
            "published_at": str(document.published_at),
            "passages": windows_around(page.text, args.find),
        }
        return ToolOutcome(json.dumps(payload), fresh, cost_usd=page.cost_usd)

    def _resolve(self, text: str) -> list[Entity]:
        return resolve_name(text, self._kb.list_entities())

    def _lookup(self, args: KbLookupInput) -> ToolOutcome:
        names = (args.entity, args.counterparty)
        ids = sorted({e.entity_id for name in names for e in self._resolve(name)})
        edges = self._kb.edges_between(ids) if len(ids) > 1 else []
        rows = []
        for edge in edges:
            known = self._kb.evidence(edge.evidence_ids)
            quotes = [e.claim.quote for e in known if self._cut is None or self._cut.admits(e)]
            rows.append({"edge_id": edge.edge_id, "basis": edge.exposure_basis, "quotes": quotes})
        return ToolOutcome(json.dumps(rows), self._lead("kb:" + ",".join(ids)))

    def _events(self, args: EventDbInput) -> ToolOutcome:
        rows = [
            {"company": e.name, "yf_symbol": e.yf_symbol, "event_date": str(e.event_date)}
            for e in self._kb.events(args.shock_class)
        ]
        return ToolOutcome(json.dumps(rows), self._lead(f"events:{args.shock_class}"))
