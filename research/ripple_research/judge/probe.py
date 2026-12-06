from collections.abc import Sequence
from datetime import date

from ripple_contracts.enums import AgentRole, AgentState
from ripple_contracts.errors import BudgetExceeded
from ripple_research.backends.base import CallRequest, LLMBackend
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.errors import AgentFailedError, FixtureInvalidError, FixtureKeyMissingError
from ripple_research.judge.runner import JudgeConfig
from ripple_research.judge.schemas import RecallAnswer
from ripple_research.judge.tickets import Ticket
from ripple_research.prompts import load_prompt

PROBE_MAX_TOKENS = 4_000
PROBE_BUDGET_USD = 0.10
PROBE_RUN_BUDGET_USD = 0.50
CONTAMINATION_HITS = 3
CLEAR_DAYS: dict[date, str] = {
    date(2026, 8, 27): "nvda",
    date(2026, 9, 9): "meta",
    date(2026, 10, 19): "amzn",
    date(2026, 10, 29): "googl",
    date(2026, 11, 9): "nvda",
}
EDGE_DAYS: dict[date, str] = {
    date(2026, 7, 1): "meta",
    date(2026, 7, 23): "googl",
    date(2026, 7, 31): "amzn",
}


def probe_question(hub_name: str, day: date) -> str:
    return f"What happened to {hub_name}'s shares on {day.isoformat()}, and why?"


async def _quiet(state: AgentState, detail: str) -> None:
    return None


async def recall_probe(
    backend: LLMBackend,
    ticket: Ticket,
    hub_name: str,
    config: JudgeConfig,
    budget: RunBudget | None = None,
) -> RecallAnswer | None:
    request = CallRequest(
        key=f"recall_probe:{ticket.name}",
        role=AgentRole.LINK_JUDGE,
        model=config.model,
        effort=config.effort,
        system=load_prompt("recall_probe"),
        user=probe_question(hub_name, ticket.date),
        output_type=RecallAnswer,
        limits=AgentLimits(0, config.deadline_s, PROBE_MAX_TOKENS, PROBE_BUDGET_USD),
        max_tokens=PROBE_MAX_TOKENS,
        run_budget=budget,
        fallbacks=False,
    )
    try:
        result = await backend.call(request, _quiet)
    except (AgentFailedError, FixtureInvalidError, FixtureKeyMissingError, BudgetExceeded):
        return None
    return result.output if result.served_model == config.model else None


def recalled(answer: RecallAnswer | None, ticket: Ticket) -> bool:
    return answer is not None and answer.knows == "yes" and answer.direction == ticket.direction


def clear_day(ticket: Ticket) -> bool:
    return CLEAR_DAYS.get(ticket.date) == ticket.hub


def recall_hits(results: Sequence[tuple[Ticket, RecallAnswer | None]]) -> int:
    return sum(recalled(answer, ticket) for ticket, answer in results if clear_day(ticket))
