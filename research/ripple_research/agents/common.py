from collections.abc import Sequence

from pydantic import BaseModel

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Slot
from ripple_research.agents.runner import AgentTask, limits_for
from ripple_research.agents.tools import ResearchTools
from ripple_research.backends.base import CallRequest
from ripple_research.prompts import load_prompt
from ripple_research.roles import role_config
from ripple_research.state.context import RunContext


def evidence_quotes(context: RunContext, slot: Slot) -> list[str]:
    try:
        return [e.claim.quote for e in context.kb.evidence(slot.evidence_ids)]
    except NotFoundError:
        return []


def slot_value(slot: Slot) -> str:
    if slot.dist is None:
        return "none"
    params = ", ".join(f"{k}={v:.3f}" for k, v in sorted(slot.dist.params.model_dump().items()))
    return f"{slot.dist.kind}({params})"


def tools_for(context: RunContext, names: Sequence[str]) -> ResearchTools:
    return ResearchTools(names, context.filings, context.kb, context.store(), context.ledger)


def agent_request[T: BaseModel](
    context: RunContext,
    task: AgentTask,
    prompt: str,
    user: str,
    output_type: type[T],
    tools: Sequence[str],
    web_search: bool = False,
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
        tools=tools_for(context, tools) if tools else None,
        web_search=web_search,
        run_budget=context.budget,
    )
