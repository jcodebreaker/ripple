from collections import Counter
from collections.abc import Callable, Mapping

from ripple_contracts.enums import AgentRole, SlotStatus
from ripple_contracts.models import Shock, Slot
from ripple_research.agents.runner import AgentTask, limits_for, run_agent
from ripple_research.backends.base import CallRequest
from ripple_research.prompts import load_prompt
from ripple_research.roles import GAP_ROUND_CAPS, OWNED_KINDS, ROUND_ONE_CAPS, role_config
from ripple_research.schemas import Plan
from ripple_research.state.context import RunContext

GAP_MIN_VOI = 0.05
type Eligible = Callable[[Slot], bool]


def any_slot(slot: Slot) -> bool:
    return True


def gap_slot(slot: Slot) -> bool:
    return slot.status == SlotStatus.OPEN and (slot.voi or 0.0) >= GAP_MIN_VOI


def validate_plan(
    plan: Plan,
    slots: Mapping[str, Slot],
    round_no: int,
    caps: Mapping[AgentRole, int],
    eligible: Eligible = any_slot,
) -> list[AgentTask]:
    taken: set[str] = set()
    seen: Counter[AgentRole] = Counter()
    tasks: list[AgentTask] = []
    for assignment in plan.assignments:
        role = AgentRole(assignment.agent_role)
        index = seen[role]
        seen[role] += 1
        if index >= caps.get(role, 0):
            continue
        chosen: list[str] = []
        for slot_id in assignment.slot_ids:
            slot = slots.get(slot_id)
            if slot is None or slot_id in taken or slot.kind not in OWNED_KINDS[role]:
                continue
            if eligible(slot):
                chosen.append(slot_id)
                taken.add(slot_id)
        if chosen:
            tasks.append(AgentTask(role, round_no, index, tuple(chosen), assignment.guidance))
    return tasks


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def coverage_report(slots: list[Slot]) -> str:
    rows = ["slot_id | kind | label | status | confidence | age_days | voi"]
    ranked = sorted(slots, key=lambda s: (-(s.voi or 0.0), s.slot_id))
    rows.extend(
        f"{s.slot_id} | {s.kind} | {s.label} | {s.status} | {_fmt(s.confidence)} | "
        f"{'-' if s.age_days is None else s.age_days} | {_fmt(s.voi)}"
        for s in ranked
    )
    return "\n".join(rows)


def planner_request(
    shock: Shock,
    slots: list[Slot],
    round_no: int,
    caps: Mapping[AgentRole, int],
    context: RunContext,
) -> CallRequest[Plan]:
    config = role_config(AgentRole.PLANNER)
    system = (
        load_prompt("planner")
        .replace("{link_cap}", str(caps.get(AgentRole.LINK_RESEARCHER, 0)))
        .replace("{analogue_cap}", str(caps.get(AgentRole.ANALOGUE_RESEARCHER, 0)))
        .replace("{player_cap}", str(caps.get(AgentRole.PLAYER_PROFILER, 0)))
    )
    user = f"Shock: {shock.title} ({shock.shock_class})\nRound: {round_no}\n\n" + coverage_report(
        slots
    )
    return CallRequest(
        key=f"planner:{round_no}:0",
        role=AgentRole.PLANNER,
        model=config.model,
        effort=config.effort,
        system=system,
        user=user,
        output_type=Plan,
        limits=limits_for(AgentRole.PLANNER),
        max_tokens=config.max_tokens,
        run_budget=context.budget,
    )


async def plan_round(context: RunContext, round_no: int) -> list[AgentTask]:
    spec = context.working_spec()
    gap = round_no > 1
    caps = GAP_ROUND_CAPS if gap else ROUND_ONE_CAPS
    eligible = gap_slot if gap else any_slot
    offered = [s for s in spec.slots if eligible(s)]
    request = planner_request(spec.shock, offered, round_no, caps, context)
    task = AgentTask(AgentRole.PLANNER, round_no, 0, ())
    result = await run_agent(context, task, request)
    if result is None:
        return []
    return validate_plan(result.output, context.slots(), round_no, caps, eligible)
