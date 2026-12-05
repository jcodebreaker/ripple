from datetime import datetime

from ripple_contracts.enums import AgentRole, AgentState, PolicySource, SlotKind, SlotStatus
from ripple_contracts.models import (
    PlayerPolicyFilled,
    PolicyRow,
    PolicyTable,
    Slot,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import ANALOGUES
from ripple_testing.app.fixture_links import link_agents, run_link_researcher
from ripple_testing.app.fixture_steps import Agent, Round, slot_status

BLEND_LAMBDA = 0.5
PROPOSAL = {
    "mild": ((0.80, 0.15, 0.05), "Orders are committed quarters ahead."),
    "moderate": ((0.60, 0.25, 0.15), "Some buyers hedge their supply risk."),
    "severe": ((0.40, 0.35, 0.25), "A long gap invites a second source."),
}
GAP_VOI = 0.05
POLICY_CONFIDENCE = 0.5


def _blend(base: list[float], proposal: tuple[float, float, float]) -> list[float]:
    mixed = [
        BLEND_LAMBDA * p + (1.0 - BLEND_LAMBDA) * b for b, p in zip(base, proposal, strict=True)
    ]
    total = sum(mixed)
    rounded = [round(m / total, 4) for m in mixed]
    rounded[0] = round(1.0 - sum(rounded[1:]), 4)
    return rounded


def blended_policy(base: PolicyTable) -> PolicyTable:
    rows = [
        PolicyRow(
            bucket=row.bucket,
            probs=_blend(row.probs, PROPOSAL[row.bucket.value][0]),
            rationale=PROPOSAL[row.bucket.value][1],
            precedent="Blend of base rate and filings",
        )
        for row in base.rows
    ]
    return base.model_copy(
        update={"rows": rows, "source": PolicySource.BLEND, "blend_lambda": BLEND_LAMBDA}
    )


def run_player_profiler(round_: Round) -> None:
    slot = next((s for s in round_.spec.slots if s.kind == SlotKind.PLAYER_POLICY), None)
    if slot is None or slot.policy is None or not round_.spec.players:
        return
    player = round_.spec.players[0]
    agent = Agent(
        agent_id="player_profiler:1:0",
        role=AgentRole.PLAYER_PROFILER,
        round=1,
        slot_ids=[slot.slot_id],
    )
    round_.add(0.5, agent.status(AgentState.STARTED, f"Profiling {player.name.lower()}"))
    round_.add(1.0, agent.status(AgentState.READING, f"Checking how {player.who} rely on it", 1))
    policy = blended_policy(slot.policy)
    round_.add(0.6, PlayerPolicyFilled(player_id=player.player_id, policy=policy))
    filled = slot.model_copy(
        update={"policy": policy, "confidence": POLICY_CONFIDENCE, "status": SlotStatus.FILLED}
    )
    round_.replace_slots([filled])
    round_.searches += 1
    round_.add(0.2, slot_status([filled]))
    round_.add(0.3, agent.status(AgentState.DONE, "Response table filled", 1))


def run_analogue_researcher(round_: Round, kb: KnowledgeBase) -> None:
    shock = round_.spec.shock
    agent = Agent(
        agent_id="analogue_researcher:1:0",
        role=AgentRole.ANALOGUE_RESEARCHER,
        round=1,
        slot_ids=[str(ANALOGUES)],
    )
    known = len(kb.events(shock.shock_class))
    round_.add(0.4, agent.status(AgentState.STARTED, "Looking for comparable past events"))
    round_.add(1.2, agent.status(AgentState.SEARCHING, "Searching company filings", 1))
    round_.searches += 1
    round_.add(0.4, agent.status(AgentState.DONE, f"Kept the {known} events already on file", 1))


def research_round(round_: Round, coverage: list[Slot], kb: KnowledgeBase, now: datetime) -> None:
    open_slots = [s for s in coverage if s.status == SlotStatus.OPEN]
    for index, agent in enumerate(link_agents(open_slots, 1, 2)):
        run_link_researcher(round_, agent, kb, now, index == 0)
    run_analogue_researcher(round_, kb)
    run_player_profiler(round_)


def gap_round(round_: Round, coverage: list[Slot]) -> None:
    gaps = [s for s in coverage if s.status == SlotStatus.OPEN and (s.voi or 0.0) >= GAP_VOI]
    if not gaps:
        return
    agent = Agent(
        agent_id="link_researcher:2:0",
        role=AgentRole.LINK_RESEARCHER,
        round=2,
        slot_ids=[s.slot_id for s in gaps],
    )
    round_.add(0.4, agent.status(AgentState.STARTED, "Second look at the least certain links"))
    round_.add(0.2, slot_status(gaps, SlotStatus.RESEARCHING))
    round_.add(1.0, agent.status(AgentState.SEARCHING, "Searching recent filings", 1))
    unfilled = [s.model_copy(update={"status": SlotStatus.UNFILLED}) for s in gaps]
    round_.replace_slots(unfilled)
    round_.searches += 1
    round_.add(0.3, slot_status(unfilled))
    round_.add(0.3, agent.status(AgentState.DONE, "No verified passage found", 1))
