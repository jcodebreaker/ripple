from pathlib import Path
from typing import Annotated

import structlog
import typer

from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.settings import Settings
from ripple_engine.engine import create_engine

app = typer.Typer(no_args_is_help=True, add_completion=False)
log = structlog.get_logger("ripple_engine.cli")


@app.callback()
def main_callback() -> None:
    return None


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


def main() -> None:
    app()
