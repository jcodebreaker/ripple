import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from ripple_contracts.enums import AgentRole, SlotKind, SlotStatus
from ripple_contracts.errors import RippleError
from ripple_contracts.models import (
    AnalogueSet,
    EventRecord,
    Evidence,
    PlayerPolicyFilled,
    RunError,
    Slot,
)
from ripple_research.agents.analogue import run_analogue
from ripple_research.agents.analogue_check import Outcome, analogue_slot, check_analogues
from ripple_research.agents.extract import extract_leads
from ripple_research.agents.findings import RoundFindings
from ripple_research.agents.link import run_link
from ripple_research.agents.planner import plan_round
from ripple_research.agents.player import run_player
from ripple_research.agents.runner import DEADLINE_GRACE_S, AgentTask
from ripple_research.concurrency import Job, run_together
from ripple_research.run.specs import commit_spec, replace_slots
from ripple_research.slotref import edge_ref
from ripple_research.slots.edges import refresh_edge_slots
from ripple_research.slots.merge import (
    lambda_policy,
    merge_exists,
    merge_exposure,
    merge_policy,
    merge_priced_in,
)
from ripple_research.slots.pools import edge_pools
from ripple_research.slots.writeback import write_back
from ripple_research.state.context import RunContext
from ripple_research.state.event_log import slot_status
from ripple_research.verify.claims import Checked

ROUND_DEADLINE_CODE = "round_deadline"

type Merged = tuple[dict[str, Slot | None], dict[str, list[Evidence]]]


@dataclass
class RoundState:
    tasks: list[AgentTask]
    before: dict[str, Slot]
    findings: RoundFindings = field(default_factory=RoundFindings)
    checked: list[Checked] = field(default_factory=list)
    analogues: list[Outcome] = field(default_factory=list)
    complete: bool = False
    start: dict[str, Slot] = field(default_factory=dict)


def _job(context: RunContext, task: AgentTask, findings: RoundFindings) -> Job:
    async def link() -> None:
        findings.leads[task.key] = await run_link(context, task)

    async def analogue() -> None:
        findings.analogues = await run_analogue(context, task)

    async def player() -> None:
        findings.policy = await run_player(context, task)

    jobs = {
        AgentRole.LINK_RESEARCHER: link,
        AgentRole.ANALOGUE_RESEARCHER: analogue,
        AgentRole.PLAYER_PROFILER: player,
    }
    return jobs[task.role]


def mark_researching(context: RunContext, tasks: Sequence[AgentTask]) -> None:
    owners = {s: t.key for t in tasks for s in t.slot_ids}
    spec = context.working_spec()
    slots = [
        s.model_copy(update={"status": SlotStatus.RESEARCHING, "owner": owners[s.slot_id]})
        if s.slot_id in owners
        else s
        for s in spec.slots
    ]
    context.spec = spec.model_copy(update={"slots": slots})
    context.log.emit(slot_status(context.spec.slots))


def merge_claims(context: RunContext, state: RoundState) -> Merged:
    slots = context.slots()
    new: dict[str, list[Evidence]] = {}
    for item in state.checked:
        if item.accepted:
            new.setdefault(item.slot_id, []).append(item.evidence)
    assigned = {s for t in state.tasks if t.role == AgentRole.LINK_RESEARCHER for s in t.slot_ids}
    touched = sorted((assigned if state.complete else set()) | set(new))
    pools = edge_pools(context, touched, new)
    merged: dict[str, Slot | None] = {}
    for slot_id in touched:
        slot, fresh = slots[slot_id], new.get(slot_id, [])
        ref = edge_ref(slot_id)
        pool = pools.get(str(ref.edge), []) if ref is not None else []
        if slot.kind == SlotKind.EDGE_EXPOSURE:
            merged[slot_id] = merge_exposure(slot, pool, fresh)
        elif slot.kind == SlotKind.EDGE_EXISTS:
            merged[slot_id] = merge_exists(slot, pool, fresh)
        else:
            merged[slot_id] = merge_priced_in(slot, fresh)
    return merged, pools


def _special_merges(
    context: RunContext, state: RoundState
) -> tuple[dict[str, Slot | None], list[EventRecord]]:
    slots, findings = context.slots(), state.findings
    merged: dict[str, Slot | None] = {}
    added: list[EventRecord] = []
    for task in state.tasks:
        slot = slots[task.slot_ids[0]]
        if task.role == AgentRole.ANALOGUE_RESEARCHER:
            merged[slot.slot_id], added = analogue_slot(slot, state.analogues)
        if task.role == AgentRole.PLAYER_PROFILER and findings.policy is not None:
            weight = lambda_policy(context.working_spec().params)
            filled = merge_policy(slot, findings.policy, weight)
            merged[slot.slot_id] = filled
            if filled is not None and filled.policy is not None:
                context.log.emit(
                    PlayerPolicyFilled(player_id=slot.subject_id, policy=filled.policy)
                )
    return merged, added


def _settle(
    state: RoundState, merged: dict[str, Slot | None], slots: dict[str, Slot]
) -> list[Slot]:
    settled: list[Slot] = []
    for task in state.tasks:
        for slot_id in task.slot_ids:
            merged.setdefault(slot_id, None)
    for slot_id, result in sorted(merged.items()):
        if result is not None:
            settled.append(result.model_copy(update={"status": SlotStatus.FILLED}))
        elif state.complete or slot_id not in state.before:
            settled.append(slots[slot_id].model_copy(update={"status": SlotStatus.UNFILLED}))
        else:
            settled.append(state.before[slot_id])
    return settled


def ordered_events(
    current: Sequence[EventRecord], added: Sequence[EventRecord], slots: list[Slot]
) -> tuple[list[EventRecord], list[Slot]]:
    unique = {e.event_id: e for e in [*current, *added]}
    events = sorted(unique.values(), key=lambda e: (e.event_date, e.event_id))
    order = {e.event_id: i for i, e in enumerate(events)}
    ordered = [
        s.model_copy(
            update={
                "analogues": AnalogueSet(
                    event_ids=sorted(s.analogues.event_ids, key=lambda i: order.get(i, len(order)))
                )
            }
        )
        if s.analogues is not None
        else s
        for s in slots
    ]
    return events, ordered


def _pre_round(state: RoundState, slot: Slot) -> Slot:
    unfilled = slot.model_copy(update={"status": SlotStatus.UNFILLED})
    return state.start.get(slot.slot_id, unfilled)


def _roll_back(settled: list[Slot], refused: set[str], state: RoundState) -> list[Slot]:
    return [_pre_round(state, s) if s.slot_id in refused else s for s in settled]


def _analogue_checks(context: RunContext, state: RoundState) -> list[Job]:
    findings = state.findings.analogues
    tasks = [t for t in state.tasks if t.role == AgentRole.ANALOGUE_RESEARCHER]
    if findings is None or not tasks:
        return []
    slot = context.slots()[tasks[0].slot_ids[0]]

    async def check() -> None:
        await check_analogues(context, slot, findings, state.analogues)

    return [check]


async def research_step(context: RunContext, round_no: int, state: RoundState) -> None:
    await run_together([_job(context, t, state.findings) for t in state.tasks])
    leads = state.findings.all_leads(state.tasks)

    async def extract() -> None:
        await extract_leads(context, round_no, leads, state.checked)

    await run_together([extract, *_analogue_checks(context, state)])


type MergeClaims = Callable[[RunContext, RoundState], Merged]
type ResearchStep = Callable[[RunContext, int, RoundState], Awaitable[None]]


@dataclass(frozen=True)
class RoundSteps:
    merge_claims: MergeClaims = merge_claims
    research: ResearchStep = research_step


DEFAULT = RoundSteps()


def finalize_round(context: RunContext, state: RoundState, steps: RoundSteps = DEFAULT) -> None:
    claims, pools = steps.merge_claims(context, state)
    special, added = _special_merges(context, state)
    settled = _settle(state, {**claims, **special}, context.slots())
    filled = {s.slot_id: s for s in settled if s.status == SlotStatus.FILLED}
    written, refused = write_back(context, filled, pools)
    settled = _roll_back(settled, refused, state)
    spec = context.working_spec()
    slots = replace_slots(spec, settled)
    slots = refresh_edge_slots(slots, written, spec.shock.as_of)
    by_id = {e.edge_id: e for e in written}
    edges = [by_id.get(e.edge_id, e) for e in spec.edges]
    events, slots = ordered_events(spec.events, added, slots)
    update = {"slots": slots, "events": events, "edges": edges}
    commit_spec(context, spec.model_copy(update=update))
    context.log.emit(slot_status(context.working_spec().slots))


async def research_round(context: RunContext, round_no: int, steps: RoundSteps = DEFAULT) -> bool:
    context.round_started = context.clock.monotonic()
    try:
        return await _round(context, round_no, steps)
    finally:
        context.round_started = None


async def _round(context: RunContext, round_no: int, steps: RoundSteps) -> bool:
    tasks = await plan_round(context, round_no)
    if not tasks:
        return False
    slots = context.slots()
    state = RoundState(tasks, {s: slots[s] for t in tasks for s in t.slot_ids}, start=slots)
    mark_researching(context, tasks)
    remaining = context.round_remaining_s() or 0.0
    limit = (remaining + DEADLINE_GRACE_S) * max(1.0, context.settings.replay_speed)
    try:
        async with asyncio.timeout(limit):
            await steps.research(context, round_no, state)
        state.complete = True
    except RippleError:
        finalize_round(context, state, steps)
        raise
    except TimeoutError:
        message = f"research round {round_no} passed its deadline"
        context.log.emit(RunError(code=ROUND_DEADLINE_CODE, message=message, recoverable=True))
    finalize_round(context, state, steps)
    return True
