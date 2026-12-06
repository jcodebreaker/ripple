import asyncio
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from ripple_app.api.app import Builder, create_app
from ripple_app.api.server import build_server
from ripple_app.container import build_real_container
from ripple_app.errors import ContainerError
from ripple_app.judging import judge_gauge, judge_pilot
from ripple_app.log import configure_logging, get_logger
from ripple_app.profiles import profile_cli
from ripple_contracts.models import RunRequest
from ripple_contracts.protocols import Orchestrator
from ripple_contracts.settings import Settings

type OrchestratorFactory = Callable[[Settings], Orchestrator]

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


cli.add_typer(profile_cli, name="profile")
cli.command(name="judge-pilot", help="Judge after-cutoff hub days and seal them.")(judge_pilot)
cli.command(name="judge-gauge", help="One-time contamination gauge on before-cutoff days.")(
    judge_gauge
)


def main() -> None:
    cli()
