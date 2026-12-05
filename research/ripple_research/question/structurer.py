import asyncio

from ripple_contracts.enums import (
    AgentRole,
    AgentState,
    Onset,
    ResearchMode,
    ShockClass,
    Successor,
)
from ripple_contracts.errors import RippleError
from ripple_contracts.hashing import shock_content_id
from ripple_contracts.models import Entity, RunError, Shock
from ripple_research.backends.base import CallRequest
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.errors import UnsupportedQuestionError, error_code
from ripple_research.prompts import load_prompt
from ripple_research.question.parse import (
    DEFAULT_CUT,
    ParsedQuestion,
    parse_question,
    question_percentages,
)
from ripple_research.question.shock import build_shock
from ripple_research.roles import role_config
from ripple_research.schemas import StructuredShock
from ripple_research.state.context import RunContext
from ripple_research.text.names import entity_names

STRUCTURER_KEY = "structurer:0:0"
STRUCTURER_FAILED = "structurer_failed"
MAGNITUDE_TOLERANCE = 1e-9
MAX_NOTES = 5
MAX_NOTE_CHARS = 300


def universe_text(entities: list[Entity]) -> str:
    return "\n".join(f"{e.entity_id}: {', '.join(entity_names(e))}" for e in entities)


def structurer_request(
    question: str, entities: list[Entity], budget: RunBudget | None = None
) -> CallRequest[StructuredShock]:
    config = role_config(AgentRole.STRUCTURER)
    return CallRequest(
        key=STRUCTURER_KEY,
        role=AgentRole.STRUCTURER,
        model=config.model,
        effort=config.effort,
        system=load_prompt("structurer").replace("{universe}", universe_text(entities)),
        user=question,
        output_type=StructuredShock,
        limits=AgentLimits(0, config.deadline_s, config.max_output_tokens, config.cost_budget_usd),
        max_tokens=config.max_tokens,
        run_budget=budget,
    )


def _checked_magnitude(question: str, proposed: float | None, notes: list[str]) -> float:
    stated = question_percentages(question)
    if proposed is not None and any(abs(proposed - s) < MAGNITUDE_TOLERANCE for s in stated):
        return proposed
    if stated and 0.0 < stated[0] <= 1.0:
        return stated[0]
    notes.append("No cut size given; assuming 20%.")
    return DEFAULT_CUT


def from_structured(
    question: str, structured: StructuredShock, matches: list[Entity]
) -> ParsedQuestion:
    if structured.shock_class == "unsupported" or not matches:
        raise UnsupportedQuestionError(
            "the question does not fit a supported shock in the universe"
        )
    shock_class = ShockClass(structured.shock_class)
    notes = [n[:MAX_NOTE_CHARS] for n in structured.notes[:MAX_NOTES]]
    onset = Onset(structured.onset)
    if shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        magnitude = _checked_magnitude(question, structured.magnitude, notes)
        return ParsedQuestion(shock_class, matches[0], onset, None, magnitude, notes)
    successor = Successor(structured.successor or "insider")
    if successor == Successor.UNNAMED:
        successor = Successor.INSIDER
    return ParsedQuestion(shock_class, matches[0], onset, successor, None, notes)


async def _ignore(state: AgentState, detail: str) -> None:
    return None


async def _live_parse(context: RunContext, entities: list[Entity]) -> ParsedQuestion:
    question = context.request.question
    if context.backend is None:
        return parse_question(question, entities)
    request = structurer_request(question, entities, context.budget)
    limit = request.limits.deadline_s * max(1.0, context.settings.replay_speed)
    try:
        async with asyncio.timeout(limit):
            result = await context.backend.call(request, _ignore)
    except (TimeoutError, RippleError) as error:
        message = f"the question parser fell back to the offline rules: {error_text(error)}"
        context.log.emit(RunError(code=STRUCTURER_FAILED, message=message, recoverable=True))
        return parse_question(question, entities)
    matches = context.kb.resolve_entity(result.output.target_name)
    return from_structured(question, result.output, matches)


def error_text(error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return "it passed its deadline"
    return error_code(error) if isinstance(error, RippleError) else type(error).__name__


async def structure(context: RunContext) -> tuple[Shock, list[str]]:
    question = context.request.question
    entities = context.kb.list_entities()
    if context.mode == ResearchMode.OFFLINE or context.backend is None:
        parsed = parse_question(question, entities)
    else:
        parsed = await _live_parse(context, entities)
    staged = build_shock("", question, parsed, context.clock.now().date())
    shock = staged.model_copy(update={"shock_id": shock_content_id(staged)})
    return shock, list(parsed.notes)
