import asyncio
import sys
from asyncio.subprocess import PIPE
from collections.abc import AsyncIterator
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from fastapi import FastAPI
from lifecycle_support import DONE, Stepper, started, wrap
from typer.testing import CliRunner

from ripple_app import cli as cli_module
from ripple_app.api.app import create_app
from ripple_app.api.deps import Services
from ripple_app.api.server import GRACEFUL_SHUTDOWN_S, RippleServer, build_server
from ripple_app.runs.manager import RunManager
from ripple_app.runs.store import RunStore
from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import RunEvent, RunRequest
from ripple_contracts.settings import Settings
from ripple_testing.app.container import build_fake_container


def test_serve_builds_a_loopback_server(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    started: list[RippleServer] = []

    def fake_run(self: RippleServer, sockets: object = None) -> None:
        started.append(self)

    monkeypatch.setattr(cli_module, "Settings", lambda: settings)
    monkeypatch.setattr(RippleServer, "run", fake_run)
    result = CliRunner().invoke(cli_module.cli, ["serve"])
    assert result.exit_code == 0
    config = started[0].config
    assert (config.host, config.port) == (settings.host, settings.port)
    assert config.timeout_graceful_shutdown == GRACEFUL_SHUTDOWN_S
    assert isinstance(config.app, FastAPI)


def test_serve_refuses_a_public_host(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(
        cli_module, "Settings", lambda: settings.model_copy(update={"host": str(IPv4Address(0))})
    )
    result = CliRunner().invoke(cli_module.cli, ["serve"])
    assert result.exit_code == 2
    assert "only listens on 127.0.0.1" in result.output


SERVE_PROBE = """
import sys
from typer.testing import CliRunner
from ripple_app import cli
from ripple_app.api.server import RippleServer
RippleServer.run = lambda self, sockets=None: None
result = CliRunner().invoke(cli.cli, ["serve"])
assert result.exit_code == 0, result.output
print(",".join(m for m in sys.modules if m.startswith("ripple_testing")) or "clean")
"""


async def test_serve_does_not_load_the_fakes(tmp_path: Path) -> None:
    env = {"RIPPLE_DB_PATH": str(tmp_path / "r.db")}
    probe = await asyncio.create_subprocess_exec(
        sys.executable, "-c", SERVE_PROBE, env=env, stdout=PIPE, stderr=PIPE
    )
    out, err = await probe.communicate()
    assert probe.returncode == 0, err.decode()
    assert out.decode().strip() == "clean"


async def test_server_shutdown_interrupts_live_runs(tmp_path: Path, settings: Settings) -> None:
    app = create_app(settings)
    store = RunStore(tmp_path / "runs.db")
    stepper = Stepper(5)
    manager = RunManager(store, stepper, ResearchMode.OFFLINE)
    app.state.services = Services(build_fake_container(settings), manager, store, 1.0)
    run_id = manager.start("q", None, {}).run_id
    server = build_server(app, "127.0.0.1", 8787)
    server.servers = []
    server.force_exit = True
    await server.shutdown()
    assert store.get_run(run_id).status == "error"
    assert store.events_after(run_id, 0)[-1].event.type == "run.error"
    await manager.shutdown()
    assert manager.active_count() == 0


class TwoEvents:
    async def run(self, request: RunRequest) -> AsyncIterator[RunEvent]:
        yield wrap(request.run_id, 1, started(request.question))
        yield wrap(request.run_id, 2, DONE)


def test_research_streams_the_events_of_one_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    seen: list[Settings] = []

    def orchestrator(chosen: Settings) -> TwoEvents:
        seen.append(chosen)
        return TwoEvents()

    monkeypatch.setattr(cli_module, "Settings", lambda: settings)
    monkeypatch.setattr(cli_module, "real_orchestrator", orchestrator)
    out = tmp_path / "events.jsonl"
    result = CliRunner().invoke(cli_module.cli, ["research", "q", "--offline", "--jsonl", str(out)])
    assert result.exit_code == 0, result.output
    assert seen[0].research_mode == "offline"
    lines = out.read_text("utf-8").splitlines()
    assert result.output.splitlines() == lines
    assert [RunEvent.model_validate_json(line).event.type for line in lines] == [
        "run.started",
        "run.done",
    ]


def test_search_bakeoff_writes_a_report_from_a_fixed_question_set(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path
) -> None:
    from ripple_research.bakeoff import harness
    from ripple_research.bakeoff.questions import build_questions, save_questions
    from ripple_testing.fake_search import FakeSearchProvider
    from ripple_testing.research import research_kb

    questions = tmp_path / "questions.jsonl"
    save_questions(questions, build_questions(research_kb())[:2])
    providers: list[list[FakeSearchProvider]] = [[FakeSearchProvider("parallel")], []]
    monkeypatch.setattr(cli_module, "Settings", lambda: settings)
    monkeypatch.setattr(harness, "configured_providers", lambda _: providers.pop(0))
    args = ["search-bakeoff", "--questions", str(questions), "--out", str(tmp_path / "out")]
    result = CliRunner().invoke(cli_module.cli, args)
    assert result.exit_code == 0, result.output
    assert "| parallel | 2 (0) |" in result.output
    assert len(list((tmp_path / "out").glob("*/report.json"))) == 1
    assert CliRunner().invoke(cli_module.cli, args).exit_code == 2
