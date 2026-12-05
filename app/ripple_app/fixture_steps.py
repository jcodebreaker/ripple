from dataclasses import dataclass, field

from ripple_contracts.enums import AgentRole, AgentState, SlotStatus
from ripple_contracts.models import (
    AgentStatus,
    EventPayload,
    ScenarioSpec,
    Slot,
    SlotStatusChanged,
    SlotStatusItem,
)


@dataclass(frozen=True)
class Step:
    delay_s: float
    payload: EventPayload


@dataclass
class Round:
    spec: ScenarioSpec
    steps: list[Step] = field(default_factory=list)
    searches: int = 0

    def add(self, delay_s: float, payload: EventPayload) -> None:
        self.steps.append(Step(delay_s, payload))

    def replace_slots(self, updated: list[Slot]) -> None:
        by_id = {s.slot_id: s for s in updated}
        slots = [by_id.get(s.slot_id, s) for s in self.spec.slots]
        self.spec = self.spec.model_copy(update={"slots": slots})

    def slot(self, slot_id: str) -> Slot | None:
        return next((s for s in self.spec.slots if s.slot_id == slot_id), None)


@dataclass(frozen=True)
class Agent:
    agent_id: str
    role: AgentRole
    round: int
    slot_ids: list[str]

    def status(self, state: AgentState, detail: str, searches: int = 0) -> AgentStatus:
        return AgentStatus(
            agent_id=self.agent_id,
            role=self.role,
            state=state,
            round=self.round,
            detail=detail,
            slot_ids=self.slot_ids,
            searches_used=searches,
        )


def slot_item(slot: Slot, status: SlotStatus | None = None) -> SlotStatusItem:
    return SlotStatusItem(
        slot_id=slot.slot_id,
        kind=slot.kind,
        label=slot.label,
        status=status or slot.status,
        confidence=slot.confidence,
        voi=slot.voi,
        owner=slot.owner,
        evidence_count=len(slot.evidence_ids),
    )


def slot_status(slots: list[Slot], status: SlotStatus | None = None) -> SlotStatusChanged:
    return SlotStatusChanged(slots=[slot_item(s, status) for s in slots])
