from pathlib import Path
from typing import Annotated

import structlog
import typer

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.settings import Settings
from ripple_contracts.testing import InMemoryKB, make_shock
from ripple_engine.engine import create_engine

DEFAULT_RUN_ID = "run_000000000001"

app = typer.Typer(no_args_is_help=True, add_completion=False)
log = structlog.get_logger("ripple_engine.cli")


@app.command()
def simulate(
    spec: Annotated[Path, typer.Option(help="Scenario spec JSON file.")],
    out: Annotated[Path, typer.Option(help="Where to write the snapshot JSON.")],
    stage: Annotated[Stage, typer.Option(help="Snapshot stage.")] = Stage.FINAL,
    runs: Annotated[int | None, typer.Option(help="Number of runs.")] = None,
    version: Annotated[int, typer.Option(help="Snapshot version.")] = 1,
) -> None:
    n_runs = runs if runs is not None else Settings().final_runs
    loaded = ScenarioSpec.model_validate_json(spec.read_text(encoding="utf-8"))
    snapshot = create_engine().simulate(loaded, stage, version, n_runs)
    out.write_text(snapshot.model_dump_json(indent=2) + "\n", encoding="utf-8")
    log.info("snapshot_written", run_id=snapshot.run_id, n_runs=n_runs, path=str(out))


@app.command("build-spec")
def build_spec(
    question_class: Annotated[ShockClass, typer.Option(help="Shock class.")],
    target: Annotated[str, typer.Option(help="Entity id of the shocked company.")],
    out: Annotated[Path, typer.Option(help="Where to write the spec JSON.")],
    fake_kb: Annotated[
        bool, typer.Option(help="Use the synthetic in-memory knowledge base.")
    ] = False,
    magnitude: Annotated[float | None, typer.Option(help="Spending cut as a fraction.")] = None,
    run_id: Annotated[str, typer.Option(help="Run id for the spec.")] = DEFAULT_RUN_ID,
) -> None:
    if not fake_kb:
        log.error("real_kb_unavailable", hint="use ripple-data for the real knowledge base")
        raise typer.Exit(code=2)
    shock = make_shock(question_class, target, magnitude)
    spec = create_engine().build_spec(shock, InMemoryKB(), run_id)
    out.write_text(spec.model_dump_json(indent=2) + "\n", encoding="utf-8")
    log.info("spec_written", run_id=run_id, nodes=len(spec.nodes), path=str(out))


def main() -> None:
    app()
