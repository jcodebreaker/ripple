from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from ripple_contracts.settings import Settings
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.sources.edgar import EdgarClient

type Handler = Callable[[httpx.Request], httpx.Response]


class VirtualClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def now(self) -> datetime:
        return datetime(2026, 12, 4, tzinfo=UTC) + timedelta(seconds=self.t)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


class Recorder:
    def __init__(self, clock: VirtualClock, respond: Handler) -> None:
        self.clock = clock
        self.respond = respond
        self.requests: list[httpx.Request] = []
        self.times: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.times.append(self.clock.t)
        return self.respond(request)


def page(request: httpx.Request) -> httpx.Response:
    body = b"<html><body><p>Our foundry partner is TSMC.</p></body></html>"
    return httpx.Response(200, content=body, headers={"content-type": "text/html"})


def edgar_client(
    tmp_path: Path, respond: Handler, rps: float = 8.0
) -> tuple[EdgarClient, Recorder, VirtualClock]:
    clock = VirtualClock()
    recorder = Recorder(clock, respond)
    settings = Settings(db_path=tmp_path / "kb.db", docs_dir=tmp_path / "docs", sec_max_rps=rps)
    kb = SqliteKB(settings.db_path, settings.docs_dir)
    client = EdgarClient(
        settings,
        kb.documents,
        transport=httpx.MockTransport(recorder),
        clock=clock,
        on_close=kb.close,
    )
    return client, recorder, clock
