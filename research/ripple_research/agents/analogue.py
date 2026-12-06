from ripple_contracts.enums import ShockClass
from ripple_contracts.evidence import COMPANY_DOMAINS
from ripple_research.agents.common import agent_request, search_scope
from ripple_research.agents.findings import AnalogueFindings
from ripple_research.agents.runner import AgentTask, run_agent
from ripple_research.schemas import AnalogueBatch
from ripple_research.state.context import RunContext

ANALOGUE_TOOLS = ("event_db_query", "edgar_search", "edgar_fetch")
FEATURE_VALUES: dict[str, dict[str, tuple[str, ...]]] = {
    ShockClass.KEY_PERSON_DEPARTURE: {
        "onset": ("sudden", "planned"),
        "successor": ("insider", "outsider", "unnamed"),
        "founder": ("yes", "no"),
    },
    ShockClass.CUSTOMER_SPEND_CUT: {"onset": ("sudden", "planned"), "size": ("small", "large")},
}


def analogue_brief(context: RunContext, task: AgentTask) -> str:
    spec = context.working_spec()
    shock = spec.shock
    allowed = FEATURE_VALUES.get(shock.shock_class, {})
    features = "\n".join(f"- {key}: {', '.join(values)}" for key, values in allowed.items())
    known = (
        "\n".join(f"- {e.name} ({e.yf_symbol}) on {e.event_date}" for e in spec.events) or "- none"
    )
    return (
        f"Shock: {shock.title} ({shock.shock_class}); features {shock.features}\n"
        f"Guidance: {task.guidance}\n\nFeature keys and allowed values:\n{features}\n\n"
        f"Events already in the database:\n{known}"
    )


async def run_analogue(context: RunContext, task: AgentTask) -> AnalogueFindings | None:
    shock = context.working_spec().shock
    kind = str(shock.shock_class).replace("_", " ")
    objective = f"Past {kind} events at listed companies and how their shares moved"
    scope = search_scope(context, objective, COMPANY_DOMAINS, None)
    request = agent_request(
        context,
        task,
        "analogue",
        analogue_brief(context, task),
        AnalogueBatch,
        ANALOGUE_TOOLS,
        scope,
    )
    result = await run_agent(context, task, request)
    if result is None:
        return None
    return AnalogueFindings(list(result.output.events), result.model)
