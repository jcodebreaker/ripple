import asyncio
from collections.abc import AsyncIterator, Iterable

from ripple_contracts.models import EventPayload, RunEvent, Slot, SlotStatusChanged, SlotStatusItem
from ripple_research.clock import Clock


def slot_item(slot: Slot) -> SlotStatusItem:
    return SlotStatusItem(
        slot_id=slot.slot_id,
        kind=slot.kind,
        label=slot.label,
        status=slot.status,
        confidence=slot.confidence,
        voi=slot.voi,
        owner=slot.owner,
        evidence_count=len(slot.evidence_ids),
    )


def slot_status(slots: Iterable[Slot]) -> SlotStatusChanged:
    return SlotStatusChanged(slots=[slot_item(s) for s in slots])


class EventLog:
    def __init__(self, run_id: str, clock: Clock) -> None:
        self._run_id = run_id
        self._clock = clock
        self._seq = 0
        self._queue: asyncio.Queue[RunEvent | None] = asyncio.Queue()
        self._closed = False

    def emit(self, payload: EventPayload) -> RunEvent | None:
        if self._closed:
            return None
        self._seq += 1
        event = RunEvent(run_id=self._run_id, seq=self._seq, ts=self._clock.now(), event=payload)
        self._queue.put_nowait(event)
        return event

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._queue.put_nowait(None)

    async def drain(self) -> AsyncIterator[RunEvent]:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event
