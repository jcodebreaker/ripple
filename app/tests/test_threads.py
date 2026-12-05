import asyncio
import threading
from dataclasses import replace
from pathlib import Path
from typing import cast

from app_support import Runs, client_for, fake_settings

from ripple_app.api.app import create_app
from ripple_app.container import Container
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.settings import Settings
from ripple_testing.app.container import build_fake_container


class ThreadRecorder:
    def __init__(self, kb: KnowledgeBase) -> None:
        self._kb = kb
        self.calls: list[tuple[str, int, bool]] = []

    def __getattr__(self, name: str) -> object:
        target: object = getattr(self._kb, name)
        if not callable(target):
            return target

        def call(*args: object, **kwargs: object) -> object:
            self.calls.append((name, threading.get_ident(), _on_loop()))
            return target(*args, **kwargs)

        return call


def _on_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_knowledge_base_is_only_used_on_the_event_loop(tmp_path: Path) -> None:
    recorders: list[ThreadRecorder] = []

    def build(settings: Settings) -> Container:
        container = build_fake_container(settings)
        recorder = ThreadRecorder(container.kb)
        recorders.append(recorder)
        return replace(container, kb=cast(KnowledgeBase, recorder))

    settings = fake_settings(tmp_path)
    with client_for(create_app(settings, build=build)) as client:
        runs = Runs(client)
        run_id = runs.finished()
        first = client.get("/api/entities").json()[0]["entity_id"]
        for url in (
            "/api/health",
            "/api/config",
            f"/api/entities/{first}",
            "/api/ledger",
            f"/api/runs/{run_id}/snapshots/latest",
            f"/api/runs/{run_id}/values/n:nvda:mcap",
        ):
            assert client.get(url).status_code == 200, url
    calls = recorders[0].calls
    assert {name for name, _, _ in calls} >= {"list_entities", "load_snapshot", "load_spec"}
    assert all(on_loop for _, _, on_loop in calls), [c for c in calls if not c[2]]
    assert len({ident for _, ident, _ in calls}) == 1
