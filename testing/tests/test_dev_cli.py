import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from typer.testing import CliRunner

from ripple_app.server import RippleServer
from ripple_contracts.models import ScenarioSpec
from ripple_testing import cli as dev_cli
from ripple_testing.app.fixture_log import read_fixture


def test_record_fixture_writes_a_valid_log(tmp_path: Path) -> None:
    out = tmp_path / "run.jsonl"
    result = CliRunner().invoke(dev_cli.cli, ["record-fixture", "--out", str(out)])
    assert result.exit_code == 0
    events = read_fixture(out)
    assert f"Wrote {len(events)} events" in result.output
    assert events[-1].event.type == "run.done"


def test_default_fixture_is_the_committed_app_fixture() -> None:
    assert dev_cli.DEFAULT_FIXTURE.is_absolute()
    assert dev_cli.DEFAULT_FIXTURE.is_file()
    assert dev_cli.DEFAULT_FIXTURE.parts[-4:] == ("app", "tests", "fixtures", "run_nvda.jsonl")


def test_serve_runs_the_app_on_the_fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[RippleServer] = []

    def fake_run(self: RippleServer, sockets: object = None) -> None:
        started.append(self)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(RippleServer, "run", fake_run)
    result = CliRunner().invoke(dev_cli.cli, ["serve"])
    assert result.exit_code == 0, result.output
    assert isinstance(started[0].config.app, FastAPI)


def test_research_runs_offline_on_the_fakes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIPPLE_REPLAY_SPEED", "0")
    monkeypatch.setenv("RIPPLE_V0_RUNS", "100")
    monkeypatch.setenv("RIPPLE_FINAL_RUNS", "200")
    out = tmp_path / "events.jsonl"
    result = CliRunner().invoke(
        dev_cli.cli, ["research", "What if Nvidia's CEO left?", "--offline", "--jsonl", str(out)]
    )
    assert result.exit_code == 0, result.output
    lines = out.read_text("utf-8").splitlines()
    assert json.loads(lines[0])["event"]["type"] == "run.started"
    assert json.loads(lines[-1])["event"]["type"] == "run.done"


def test_build_spec_uses_the_in_memory_knowledge_base(tmp_path: Path) -> None:
    spec_path = tmp_path / "spec.json"
    arguments = ["build-spec", "--question-class", "customer_spend_cut", "--target", "msft"]
    result = CliRunner().invoke(
        dev_cli.cli, [*arguments, "--magnitude", "0.3", "--out", str(spec_path)]
    )
    assert result.exit_code == 0, result.output
    spec = ScenarioSpec.model_validate_json(spec_path.read_text(encoding="utf-8"))
    assert spec.shock.magnitude == 0.3
    assert spec.shock.target_id == "msft"
