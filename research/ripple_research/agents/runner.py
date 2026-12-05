import asyncio
from dataclasses import dataclass

from pydantic import BaseModel

from ripple_contracts.enums import AgentRole, AgentState
from ripple_contracts.errors import BudgetExceeded, RippleError
from ripple_contracts.models import AgentStatus, RunError
from ripple_research.backends.base import CallRequest, CallResult
from ripple_research.backends.budget import AgentLimits
from ripple_research.errors import AgentFailedError, error_code
from ripple_research.roles import role_config
from ripple_research.state.context import RunContext

DEADLINE_GRACE_S = 30.0


@dataclass(frozen=True)
class AgentTask:
    role: AgentRole
    round: int
    index: int | str
    slot_ids: tuple[str, ...]
    guidance: str = ""

    @property
    def key(self) -> str:
        return f"{self.role}:{self.round}:{self.index}"


def limits_for(role: AgentRole, deadline_s: float | None = None) -> AgentLimits:
    config = role_config(role)
    return AgentLimits(
        max_tool_calls=config.max_tool_calls,
        deadline_s=config.deadline_s if deadline_s is None else deadline_s,
        max_output_tokens=config.max_output_tokens,
        cost_budget_usd=config.cost_budget_usd,
    )


def status(task: AgentTask, state: AgentState, detail: str, cost: float = 0.0) -> AgentStatus:
    return AgentStatus(
        agent_id=task.key,
        role=task.role,
        state=state,
        round=task.round,
        detail=detail,
        slot_ids=list(task.slot_ids),
        cost_usd=cost,
    )


async def _call[T: BaseModel](
    context: RunContext, task: AgentTask, request: CallRequest[T]
) -> CallResult[T]:
    if context.backend is None:
        raise AgentFailedError("no research backend is available")

    async def progress(state: AgentState, detail: str) -> None:
        context.log.emit(status(task, state, detail))

    timeout = request.limits.deadline_s + DEADLINE_GRACE_S
    remaining = context.round_remaining_s()
    if remaining is not None:
        timeout = min(timeout, remaining + DEADLINE_GRACE_S)
    try:
        async with asyncio.timeout(timeout * max(1.0, context.settings.replay_speed)):
            return await context.backend.call(request, progress)
    except TimeoutError as error:
        raise AgentFailedError(f"{task.key} passed its deadline") from error


async def run_agent[T: BaseModel](
    context: RunContext, task: AgentTask, request: CallRequest[T]
) -> CallResult[T] | None:
    context.budget.check()
    context.log.emit(status(task, AgentState.STARTED, "Started"))
    try:
        result = await _call(context, task, request)
    except BudgetExceeded:
        context.log.emit(status(task, AgentState.STOPPED, "Stopped: the run's cost cap"))
        raise
    except RippleError as error:
        context.log.emit(status(task, AgentState.STOPPED, f"Stopped: {error}"))
        context.log.emit(RunError(code=error_code(error), message=str(error), recoverable=True))
        return None
    context.searches += result.searches
    detail = "Done" if result.stop_reason is None else f"Done ({result.stop_reason})"
    done = status(task, AgentState.DONE, detail, result.cost_usd)
    context.log.emit(done.model_copy(update={"searches_used": result.searches}))
    return result
