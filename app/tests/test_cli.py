import asyncio
import sys
from asyncio.subprocess import PIPE
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from fastapi import FastAPI
from lifecycle_support import Stepper
from typer.testing import CliRunner

from ripple_app import cli as cli_module
from ripple_app.container import build_container
from ripple_app.deps import Services
from ripple_app.fixture_log import read_fixture
from ripple_app.main import create_app
from ripple_app.run_manager import RunManager
from ripple_app.run_store import RunStore
from ripple_app.server import GRACEFUL_SHUTDOWN_S, RippleServer, build_server
from ripple_contracts.enums import ResearchMode
from ripple_contracts.settings import Settings


def test_record_fixture_writes_a_valid_log(tmp_path: Path) -> None:
    out = tmp_path / "run.jsonl"
    result = CliRunner().invoke(cli_module.cli, ["record-fixture", "--out", str(out)])
    assert result.exit_code == 0
    events = read_fixture(out)
    assert f"Wrote {len(events)} events" in result.output
    assert events[-1].event.type == "run.done"


def test_serve_builds_a_loopback_server(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    started: list[RippleServer] = []

    def fake_run(self: RippleServer, sockets: object = None) -> None:
        started.append(self)

    monkeypatch.setattr(
        cli_module, "Settings", lambda: settings.model_copy(update={"use_fakes": False})
    )
    monkeypatch.setattr(RippleServer, "run", fake_run)
    result = CliRunner().invoke(cli_module.cli, ["serve", "--fakes"])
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


def test_default_fixture_path_is_inside_the_package() -> None:
    assert cli_module.DEFAULT_FIXTURE.is_absolute()
    assert cli_module.DEFAULT_FIXTURE.is_file()


def test_main_shows_help_without_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["ripple"])
    with pytest.raises(SystemExit):
        cli_module.main()


SERVE_PROBE = """
import sys
from typer.testing import CliRunner
from ripple_app import cli
from ripple_app.server import RippleServer
RippleServer.run = lambda self, sockets=None: None
result = CliRunner().invoke(cli.cli, ["serve"])
assert result.exit_code == 0, result.output
fakes = ("ripple_contracts.testing", "ripple_app.fixture_log", "ripple_app.fixture_orchestrator")
print(",".join(m for m in fakes if m in sys.modules) or "clean")
"""


async def test_serve_does_not_load_the_fakes(tmp_path: Path) -> None:
    env = {"RIPPLE_DB_PATH": str(tmp_path / "r.db"), "RIPPLE_USE_FAKES": "0"}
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
    app.state.services = Services(build_container(settings), manager, store, 1.0)
    run_id = manager.start("q", None, {}).run_id
    server = build_server(app, "127.0.0.1", 8787)
    server.servers = []
    server.force_exit = True
    await server.shutdown()
    assert store.get_run(run_id).status == "error"
    assert store.events_after(run_id, 0)[-1].event.type == "run.error"
    await manager.shutdown()
    assert manager.active_count() == 0
