import asyncio
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from ripple_app.api.app import Builder, create_app
from ripple_app.api.server import build_server
from ripple_app.container import REPO_ROOT, build_real_container
from ripple_app.errors import ContainerError
from ripple_app.judging import judge_gauge, judge_pilot
from ripple_app.log import configure_logging, get_logger
from ripple_app.profiles import profile_cli
from ripple_contracts.models import RunRequest
from ripple_contracts.protocols import Orchestrator
from ripple_contracts.settings import Settings

type OrchestratorFactory = Callable[[Settings], Orchestrator]
DEFAULT_BAKEOFF_QUESTIONS = REPO_ROOT / "research" / "bakeoff" / "questions.jsonl"
DEFAULT_BAKEOFF_OUT = REPO_ROOT / "var" / "bakeoff"

cli = typer.Typer(add_completion=False, no_args_is_help=True, help="Ripple API server and UI.")


def run_server(settings: Settings, build: Builder) -> None:
    configure_logging(settings)
    try:
        server = build_server(create_app(settings, build), settings.host, settings.port)
    except ContainerError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    get_logger("ripple_app").info("serving", url=f"http://{settings.host}:{settings.port}")
    server.run()


async def stream(orchestrator: Orchestrator, question: str, jsonl: Path | None) -> None:
    request = RunRequest(run_id="run_" + uuid.uuid4().hex[:12], question=question)
    lines: list[str] = []
    async for event in orchestrator.run(request):
        line = event.model_dump_json()
        lines.append(line)
        typer.echo(line)
    if jsonl is not None:
        jsonl.write_text("\n".join(lines) + "\n", "utf-8")


def run_question(
    settings: Settings,
    factory: OrchestratorFactory,
    question: str,
    offline: bool,
    jsonl: Path | None,
) -> None:
    if offline:
        settings = settings.model_copy(update={"research_mode": "offline"})
    asyncio.run(stream(factory(settings), question, jsonl))


def real_orchestrator(settings: Settings) -> Orchestrator:
    return build_real_container(settings).orchestrator


@cli.command()
def serve() -> None:
    run_server(Settings(), build_real_container)


@cli.command()
def research(
    question: str,
    offline: Annotated[bool, typer.Option("--offline", help="Replay recorded fixtures.")] = False,
    jsonl: Annotated[Path | None, typer.Option("--jsonl", help="Write events here.")] = None,
) -> None:
    run_question(Settings(), real_orchestrator, question, offline, jsonl)


@cli.command(name="search-bakeoff")
def search_bakeoff(
    questions: Annotated[
        Path, typer.Option("--questions", help="Question set; built from the KB if missing.")
    ] = DEFAULT_BAKEOFF_QUESTIONS,
    out: Annotated[Path, typer.Option("--out", help="Reports go in a dated folder here.")] = (
        DEFAULT_BAKEOFF_OUT
    ),
) -> None:
    from ripple_research.bakeoff.harness import configured_providers, run_bakeoff
    from ripple_research.bakeoff.questions import build_questions, load_questions, save_questions
    from ripple_research.bakeoff.report import markdown, write_report
    from ripple_research.clock import SystemClock

    settings = Settings()
    configure_logging(settings)
    providers = configured_providers(settings)
    if not providers:
        typer.echo("No search provider is set up (PARALLEL_API_KEY or a Claude key).", err=True)
        raise typer.Exit(2)
    if questions.exists():
        chosen = load_questions(questions)
    else:
        from ripple_data.factory import open_sqlite_kb

        kb = open_sqlite_kb(settings)
        try:
            chosen = build_questions(kb)
        finally:
            kb.close()
        save_questions(questions, chosen)
        typer.echo(f"wrote {len(chosen)} questions to {questions}")
    clock = SystemClock()
    report = asyncio.run(run_bakeoff(chosen, providers, settings.cost_cap_usd, clock))
    directory = write_report(report, out / clock.now().strftime("%Y%m%dT%H%M%SZ"))
    typer.echo(markdown(report))
    typer.echo(f"report written to {directory}")


cli.add_typer(profile_cli, name="profile")
cli.command(name="judge-pilot", help="Judge after-cutoff hub days and seal them.")(judge_pilot)
cli.command(name="judge-gauge", help="One-time contamination gauge on before-cutoff days.")(
    judge_gauge
)


def main() -> None:
    cli()
