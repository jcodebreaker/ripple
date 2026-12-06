from pathlib import Path
from typing import Annotated

import typer

from ripple_app.cli import run_question, run_server
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ShockClass
from ripple_contracts.protocols import Orchestrator
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_testing import FakeFilingSource, InMemoryKB, make_shock
from ripple_testing.app.container import build_fake_container
from ripple_testing.app.fixture_log import write_fixture
from ripple_testing.goldens.database import freeze_database
from ripple_testing.goldens.killtest_recording import freeze_recording

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURE = REPO_ROOT / "app" / "tests" / "fixtures" / "run_nvda.jsonl"
DEFAULT_RUN_ID = "run_000000000001"
LIVE_DATABASE = REPO_ROOT / "var" / "ripple.db"
FROZEN_DATABASE = REPO_ROOT / "var" / "goldens" / "ripple.db"
RECORDING = REPO_ROOT / "var" / "goldens" / "killtest.json"
PRESWITCH = REPO_ROOT / "var" / "goldens" / "killtest_preswitch.json"
KILLTEST_GOLDEN = REPO_ROOT / "data" / "tests" / "goldens" / "killtest_sha256.json"
PRESWITCH_RECORD = REPO_ROOT / "data" / "tests" / "goldens" / "killtest_preswitch_sha256.json"

cli = typer.Typer(
    add_completion=False, no_args_is_help=True, help="Developer commands on the synthetic fakes."
)


def fake_research_orchestrator(settings: Settings) -> Orchestrator:
    filings = FakeFilingSource(settings.docs_dir)
    return create_orchestrator(InMemoryKB(), create_engine(), SnapshotViewer(), filings, settings)


@cli.command()
def serve() -> None:
    run_server(Settings(), build_fake_container)


@cli.command("record-fixture")
def record_fixture(
    out: Annotated[Path, typer.Option(help="Where to write the event log.")] = DEFAULT_FIXTURE,
) -> None:
    count = write_fixture(out)
    typer.echo(f"Wrote {count} events to {out}")


@cli.command()
def research(
    question: str,
    offline: Annotated[bool, typer.Option("--offline", help="Replay recorded fixtures.")] = False,
    jsonl: Annotated[Path | None, typer.Option("--jsonl", help="Write events here.")] = None,
) -> None:
    run_question(Settings(), fake_research_orchestrator, question, offline, jsonl)


@cli.command("build-spec")
def build_spec(
    question_class: Annotated[ShockClass, typer.Option(help="Shock class.")],
    target: Annotated[str, typer.Option(help="Entity id of the shocked company.")],
    out: Annotated[Path, typer.Option(help="Where to write the spec JSON.")],
    magnitude: Annotated[float | None, typer.Option(help="Spending cut as a fraction.")] = None,
    run_id: Annotated[str, typer.Option(help="Run id for the spec.")] = DEFAULT_RUN_ID,
) -> None:
    shock = make_shock(question_class, target, magnitude)
    spec = SnapshotViewer().label(create_engine().build_spec(shock, InMemoryKB(), run_id))
    out.write_text(spec.model_dump_json(indent=2) + "\n", encoding="utf-8")
    typer.echo(f"Wrote a spec with {len(spec.nodes)} nodes to {out}")


@cli.command("freeze-golden-db")
def freeze_golden_db(
    source: Annotated[Path, typer.Option(help="The knowledge base to copy.")] = LIVE_DATABASE,
    target: Annotated[Path, typer.Option(help="Where the kill-test goldens read it.")] = (
        FROZEN_DATABASE
    ),
) -> None:
    if not source.is_file():
        typer.echo(f"{source} is absent: the kill-test goldens keep their frozen copy")
        return
    typer.echo(f"Froze {source} to {target} (sha256 {freeze_database(source, target)})")


@cli.command("freeze-killtest-recording")
def freeze_killtest_recording(
    recording: Annotated[Path, typer.Option(help="The kill-test recording.")] = RECORDING,
    golden: Annotated[Path, typer.Option(help="The committed digests.")] = KILLTEST_GOLDEN,
    target: Annotated[Path, typer.Option(help="The frozen copy.")] = PRESWITCH,
    record: Annotated[Path, typer.Option(help="Its committed digest.")] = PRESWITCH_RECORD,
) -> None:
    found = freeze_recording(recording, golden, target, record)
    typer.echo(f"Froze the predictions of {recording} to {target} (sha256 {found})")


def main() -> None:
    cli()
