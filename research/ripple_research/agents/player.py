from dataclasses import replace

from ripple_research.agents.common import agent_request
from ripple_research.agents.runner import AgentTask, run_agent
from ripple_research.prompts import load_prompt
from ripple_research.schemas import PolicyProposal
from ripple_research.state.context import RunContext

PLAYER_TOOLS = ("kb_lookup",)


def player_brief(context: RunContext, task: AgentTask) -> str:
    spec = context.working_spec()
    lines = [f"Shock: {spec.shock.title}", f"Guidance: {task.guidance}"]
    for player in spec.players:
        members = ", ".join(context.entity(m).name for m in player.member_ids)
        lines.append(f"Player {player.player_id}: {player.name}; {player.who}; members: {members}")
        lines.append(f"It sees: {player.sees}")
    return "\n".join(lines)


def actions_text(context: RunContext) -> str:
    players = context.working_spec().players
    if not players:
        return "- hold\n- trim\n- counter"
    return "\n".join(f"- `{a.action_id}`: {a.label}. {a.description}" for a in players[0].actions)


async def run_player(context: RunContext, task: AgentTask) -> PolicyProposal | None:
    request = agent_request(
        context, task, "player", player_brief(context, task), PolicyProposal, PLAYER_TOOLS
    )
    system = load_prompt("player").replace("{actions}", actions_text(context))
    result = await run_agent(context, task, replace(request, system=system))
    return None if result is None else result.output
