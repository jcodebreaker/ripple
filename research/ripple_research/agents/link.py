from ripple_contracts.enums import SlotKind
from ripple_research.agents.common import agent_request, evidence_quotes, slot_value
from ripple_research.agents.runner import AgentTask, run_agent
from ripple_research.roles import GAP_LINK_DEADLINE_S
from ripple_research.schemas import Lead, LeadBatch
from ripple_research.slotref import slot_entity_ids
from ripple_research.state.context import RunContext

LINK_TOOLS = ("edgar_search", "edgar_fetch", "kb_lookup")


def _company(context: RunContext, entity_id: str) -> str:
    entity = context.entity(entity_id)
    return f"{entity.name} (CIK {entity.cik or 'unknown'})"


def link_brief(context: RunContext, task: AgentTask) -> str:
    slots = context.slots()
    hub = context.working_spec().shock.target_id
    lines = [f"Shock: {context.working_spec().shock.title}", f"Guidance: {task.guidance}", ""]
    for slot_id in task.slot_ids:
        slot = slots[slot_id]
        companies = " and ".join(_company(context, e) for e in slot_entity_ids(slot, hub))
        quotes = "; ".join(evidence_quotes(context, slot)) or "none"
        lines.append(
            f"- {slot_id} ({slot.kind}): {slot.label}. Companies: {companies}. "
            f"Current value: {slot_value(slot)}. Evidence so far: {quotes}"
        )
    return "\n".join(lines)


async def run_link(context: RunContext, task: AgentTask) -> list[Lead]:
    slots = context.slots()
    recent = any(slots[s].kind == SlotKind.PRICED_IN for s in task.slot_ids)
    deadline = GAP_LINK_DEADLINE_S if task.round > 1 else None
    request = agent_request(
        context, task, "link", link_brief(context, task), LeadBatch, LINK_TOOLS, recent, deadline
    )
    result = await run_agent(context, task, request)
    if result is None:
        return []
    return [lead for lead in result.output.leads if lead.slot_id in task.slot_ids]
