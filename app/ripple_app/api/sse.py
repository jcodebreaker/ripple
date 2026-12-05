import asyncio
from collections.abc import AsyncGenerator, AsyncIterator

from anyio import to_thread

from ripple_app.runs.events import ends_run
from ripple_app.runs.ids import parse_count
from ripple_app.runs.manager import RunManager
from ripple_app.runs.store import RunStore
from ripple_contracts.models import RunEvent

PING = "event: ping\ndata: {}\n\n"


def format_event(event: RunEvent) -> str:
    return f"id: {event.seq}\nevent: {event.event.type}\ndata: {event.model_dump_json()}\n\n"


def is_terminal(event: RunEvent) -> bool:
    return ends_run(event.event)


def resume_point(last_event_id: str | None, after: int | None) -> int:
    from_header = parse_count(last_event_id)
    if from_header is not None:
        return from_header
    return max(0, after or 0)


async def event_stream(
    manager: RunManager, store: RunStore, run_id: str, after: int, heartbeat_s: float
) -> AsyncGenerator[str]:
    queue = manager.subscribe(run_id)
    try:
        last = after
        for event in await to_thread.run_sync(store.events_after, run_id, after):
            yield format_event(event)
            last = event.seq
            if is_terminal(event):
                return
        if queue is None:
            return
        async for item in live_events(queue, last, heartbeat_s):
            if item is None:
                yield PING
                continue
            yield format_event(item)
            if is_terminal(item):
                return
    finally:
        if queue is not None:
            manager.unsubscribe(run_id, queue)


async def live_events(
    queue: asyncio.Queue[RunEvent | None], last: int, heartbeat_s: float
) -> AsyncIterator[RunEvent | None]:
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=heartbeat_s)
        except TimeoutError:
            yield None
            continue
        if item is None:
            return
        if item.seq > last:
            last = item.seq
            yield item
