import asyncio
from pathlib import Path

import pytest
from lifecycle_support import (
    DONE,
    BrokenStore,
    DeadStore,
    SlowCleanup,
    Stepper,
    collect,
    note,
    settle,
    take,
    wrap,
)

from ripple_app.api.sse import PING, event_stream, live_events
from ripple_app.errors import ApiError, RunLimitError
from ripple_app.runs.manager import RunManager
from ripple_app.runs.store import RunStore
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import RunEvent, RunSummary
from ripple_contracts.protocols import Orchestrator

TOTAL = 8


def _manager(store: RunStore, orchestrator: Orchestrator, max_active: int = 2) -> RunManager:
    return RunManager(store, orchestrator, ResearchMode.OFFLINE, max_active=max_active)


@pytest.fixture
def store(tmp_path: Path) -> RunStore:
    return RunStore(tmp_path / "runs.db")


async def test_mid_run_resume_has_no_gaps_or_duplicates(store: RunStore) -> None:
    stepper = Stepper(TOTAL)
    manager = _manager(store, stepper)
    run_id = manager.start("q", None, {}).run_id
    stepper.release(2)
    await settle()
    first = event_stream(manager, store, run_id, 0, 5.0)
    head = await take(first, 3)
    await first.aclose()
    assert head == [1, 2, 3]
    assert manager.subscriber_count(run_id) == 0
    stepper.release(2)
    await settle()
    assert manager.is_live(run_id)
    second = event_stream(manager, store, run_id, head[-1], 5.0)
    resumed = asyncio.create_task(collect(second))
    await settle()
    stepper.release(TOTAL)
    frames = await resumed
    seqs = [int(f.split("\n", 1)[0][4:]) for f in frames if f.startswith("id: ")]
    assert seqs == list(range(4, TOTAL + 1))
    assert manager.subscriber_count(run_id) == 0


async def test_slot_frees_after_429_once_a_run_finishes(store: RunStore) -> None:
    stepper = Stepper(3)
    manager = _manager(store, stepper)
    first = manager.start("a", None, {})
    manager.start("b", None, {})
    with pytest.raises(RunLimitError):
        manager.start("c", None, {})
    stepper.release(2, "a")
    await manager.wait(first.run_id)
    await settle()
    assert manager.active_count() == 1
    assert manager.start("c", None, {}).status == "running"
    await manager.shutdown()


async def test_storage_failure_frees_the_slot_and_closes_viewers(tmp_path: Path) -> None:
    loop_errors: list[object] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, ctx: loop_errors.append(ctx))
    store = BrokenStore(tmp_path / "runs.db")
    manager = _manager(store, Stepper(3))
    first = manager.start("a", None, {})
    queue = manager.subscribe(first.run_id)
    manager.start("b", None, {})
    await settle()
    assert manager.active_count() == 0
    assert queue is not None
    assert queue.get_nowait() is None
    assert store.get_run(first.run_id).status == "error"
    assert manager.start("c", None, {}).status == "running"
    await manager.shutdown()
    assert loop_errors == []


async def test_total_storage_failure_still_frees_the_slot(tmp_path: Path) -> None:
    store = DeadStore(tmp_path / "runs.db")
    manager = _manager(store, Stepper(3), max_active=1)
    run = manager.start("a", None, {})
    queue = manager.subscribe(run.run_id)
    await settle()
    assert manager.active_count() == 0
    assert queue is not None
    assert queue.get_nowait() is None
    assert store.get_run(run.run_id).status == "running"
    assert manager.visible(store.get_run(run.run_id)).status == "error"


async def test_shutdown_with_an_attached_viewer_interrupts_the_run(store: RunStore) -> None:
    manager = _manager(store, Stepper(TOTAL))
    run_id = manager.start("q", None, {}).run_id
    viewer = asyncio.create_task(collect(event_stream(manager, store, run_id, 0, 5.0)))
    await settle()
    await asyncio.wait_for(manager.shutdown(), timeout=2.0)
    frames = await asyncio.wait_for(viewer, timeout=2.0)
    assert frames[-1].startswith("id: 2\nevent: run.error")
    assert '"interrupted"' in frames[-1]
    assert store.get_run(run_id).status == "error"
    assert manager.active_count() == 0


async def test_a_bad_parent_is_404_even_with_a_question(store: RunStore) -> None:
    manager = _manager(store, Stepper(TOTAL))
    with pytest.raises(ApiError) as caught:
        manager.start("What if Nvidia's CEO left?", "run_missing", {})
    assert caught.value.status == 404


async def test_live_events_drop_already_sent_and_stop_at_the_sentinel() -> None:
    queue: asyncio.Queue[RunEvent | None] = asyncio.Queue()
    for seq in (2, 3, 4):
        queue.put_nowait(wrap("run_x", seq, note(seq)))
    queue.put_nowait(None)
    seen = [item.seq async for item in live_events(queue, 3, 5.0) if item is not None]
    assert seen == [4]


async def test_live_events_heartbeat_when_idle() -> None:
    queue: asyncio.Queue[RunEvent | None] = asyncio.Queue()
    stream = live_events(queue, 0, 0.01)
    assert await anext(stream) is None
    queue.put_nowait(None)
    assert [item async for item in stream] == []


async def test_finished_run_without_terminal_event_stream_ends(store: RunStore) -> None:
    manager = _manager(store, Stepper(TOTAL))
    run = RunSummary(
        run_id="run_old",
        question="q",
        title="q",
        status="done",
        stage=None,
        n_runs=None,
        created_at=wrap("run_old", 1, DONE).ts,
        research_mode=ResearchMode.OFFLINE,
    )
    store.create_run(run, None)
    store.append_event(wrap("run_old", 1, note(1)))
    frames = await collect(event_stream(manager, store, "run_old", 0, 5.0))
    assert len(frames) == 1
    assert PING not in frames


async def test_interrupt_skips_a_run_that_already_finished(store: RunStore) -> None:
    stepper = Stepper(3)
    manager = _manager(store, stepper)
    run_id = manager.start("q", None, {}).run_id
    task = next(t for t in asyncio.all_tasks() if t is not asyncio.current_task())
    stepper.release(3)
    while not task.done():
        await asyncio.sleep(0)
    assert manager.is_live(run_id)
    assert manager.interrupt_all() == []
    await settle()
    assert store.get_run(run_id).status == "done"
    assert store.events_after(run_id, 0)[-1].event.type == "run.done"


async def test_shutdown_waits_for_interrupted_runs_to_clean_up(store: RunStore) -> None:
    slow = SlowCleanup()
    manager = _manager(store, slow)
    manager.start("q", None, {})
    await settle()
    manager.interrupt_all()
    await manager.shutdown()
    assert slow.cleaned
