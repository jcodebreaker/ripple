from pathlib import Path

import pytest
from typer.testing import CliRunner

from ripple_contracts.models import ScenarioSpec
from ripple_contracts.results import SimResult
from ripple_engine.cli import app


def test_simulate_writes_a_result(tmp_path: Path, cut_spec: ScenarioSpec) -> None:
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(cut_spec.model_dump_json(), encoding="utf-8")
    out = tmp_path / "result.json"
    simulated = CliRunner().invoke(
        app,
        ["simulate", "--spec", str(spec_path), "--stage", "v0", "--runs", "300", "--out", str(out)],
    )
    assert simulated.exit_code == 0, simulated.output
    result = SimResult.model_validate_json(out.read_text(encoding="utf-8"))
    assert result.n_runs == 300
    assert result.stage == "v0"
    assert result.spec_hash == cut_spec.input_hash


def test_simulate_defaults_to_settings_runs(
    tmp_path: Path, key_spec: ScenarioSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RIPPLE_FINAL_RUNS", "120")
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(key_spec.model_dump_json(), encoding="utf-8")
    out = tmp_path / "result.json"
    result = CliRunner().invoke(app, ["simulate", "--spec", str(spec_path), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert SimResult.model_validate_json(out.read_text(encoding="utf-8")).n_runs == 120
