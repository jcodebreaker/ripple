from collections.abc import Sequence
from dataclasses import dataclass, field

from ripple_research.agents.runner import AgentTask
from ripple_research.schemas import Lead, PolicyProposal, ProposedEvent


@dataclass(frozen=True)
class AnalogueFindings:
    events: list[ProposedEvent]
    model: str


@dataclass
class RoundFindings:
    leads: dict[str, list[Lead]] = field(default_factory=dict)
    analogues: AnalogueFindings | None = None
    policy: PolicyProposal | None = None

    def all_leads(self, tasks: Sequence[AgentTask]) -> list[Lead]:
        return [lead for t in tasks for lead in self.leads.get(t.key, [])]
