from collections.abc import Iterable, Sequence
from datetime import timedelta

from pydantic import BaseModel

from ripple_contracts.errors import NotFoundError
from ripple_contracts.evidence import COMPANY_DOMAINS, FILING_DOMAINS
from ripple_contracts.models import Slot
from ripple_research.agents.runner import AgentTask, limits_for
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.base import CallRequest
from ripple_research.prompts import load_prompt
from ripple_research.roles import role_config
from ripple_research.search.agent_search import AgentSearch, SearchScope
from ripple_research.state.context import RunContext
from ripple_research.verify.as_of import as_of_cut


def evidence_quotes(context: RunContext, slot: Slot) -> list[str]:
    try:
        found = context.kb.evidence(slot.evidence_ids)
    except NotFoundError:
        return []
    cut = as_of_cut(context)
    return [e.claim.quote for e in found if cut.admits(e)]


def slot_value(slot: Slot) -> str:
    if slot.dist is None:
        return "none"
    params = ", ".join(f"{k}={v:.3f}" for k, v in sorted(slot.dist.params.model_dump().items()))
    return f"{slot.dist.kind}({params})"


def search_scope(
    context: RunContext, objective: str, entity_ids: Iterable[str], lookback_days: int | None
) -> SearchScope:
    cut = as_of_cut(context)
    domains = sorted({d for e in entity_ids for d in COMPANY_DOMAINS.get(e, ())})
    return SearchScope(
        objective=objective,
        include_domains=(*sorted(FILING_DOMAINS), *domains),
        after_date=None if lookback_days is None else cut.as_of - timedelta(days=lookback_days),
        published_before=cut.as_of,
        strict=cut.strict,
    )


def web_for(context: RunContext, scope: SearchScope | None) -> AgentSearch | None:
    limit = context.settings.max_searches_per_agent
    if scope is None or context.search is None or not context.search.available or limit <= 0:
        return None
    return AgentSearch(context.search, scope, limit)


def tools_for(
    context: RunContext, names: Sequence[str], scope: SearchScope | None = None
) -> ResearchTools:
    web = web_for(context, scope)
    offered = [*names, "web_search"] if web is not None else list(names)
    store, cut = context.store(), as_of_cut(context)
    return ResearchTools(offered, context.filings, context.kb, store, context.ledger, web, cut)


def agent_request[T: BaseModel](
    context: RunContext,
    task: AgentTask,
    prompt: str,
    user: str,
    output_type: type[T],
    tools: Sequence[str],
    scope: SearchScope | None = None,
    deadline_s: float | None = None,
) -> CallRequest[T]:
    config = role_config(task.role)
    return CallRequest(
        key=task.key,
        role=task.role,
        model=config.model,
        effort=config.effort,
        system=load_prompt(prompt),
        user=user,
        output_type=output_type,
        limits=limits_for(task.role, deadline_s),
        max_tokens=config.max_tokens,
        tools=tools_for(context, tools, scope) if tools else None,
        run_budget=context.budget,
    )
