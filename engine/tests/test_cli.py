from pathlib import Path

import pytest
from typer.testing import CliRunner

from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_engine.cli import app


def test_build_spec_and_simulate(tmp_path: Path) -> None:
    runner = CliRunner()
    spec_path = tmp_path / "spec.json"
    built = runner.invoke(
        app,
        [
            "build-spec",
            "--question-class",
            "customer_spend_cut",
            "--target",
            "msft",
            "--magnitude",
            "0.3",
            "--fake-kb",
            "--out",
            str(spec_path),
        ],
    )
    assert built.exit_code == 0, built.output
    spec = ScenarioSpec.model_validate_json(spec_path.read_text(encoding="utf-8"))
    assert spec.shock.magnitude == 0.3
    out = tmp_path / "snapshot.json"
    simulated = runner.invoke(
        app,
        ["simulate", "--spec", str(spec_path), "--stage", "v0", "--runs", "300", "--out", str(out)],
    )
    assert simulated.exit_code == 0, simulated.output
    snapshot = Snapshot.model_validate_json(out.read_text(encoding="utf-8"))
    assert snapshot.n_runs == 300
    assert snapshot.stage == "v0"


def test_simulate_defaults_to_settings_runs(
    tmp_path: Path, key_spec: ScenarioSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RIPPLE_FINAL_RUNS", "120")
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(key_spec.model_dump_json(), encoding="utf-8")
    out = tmp_path / "snapshot.json"
    result = CliRunner().invoke(app, ["simulate", "--spec", str(spec_path), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert Snapshot.model_validate_json(out.read_text(encoding="utf-8")).n_runs == 120


def test_build_spec_needs_the_fake_kb(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        [
            "build-spec",
            "--question-class",
            "key_person_departure",
            "--target",
            "nvda",
            "--out",
            str(tmp_path / "x.json"),
        ],
    )
    assert result.exit_code == 2
    assert not (tmp_path / "x.json").exists()
