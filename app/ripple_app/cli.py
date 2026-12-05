from pathlib import Path
from typing import Annotated

import typer

from ripple_app.errors import ContainerError
from ripple_app.log import configure_logging, get_logger
from ripple_app.main import create_app
from ripple_app.server import build_server
from ripple_contracts.settings import Settings

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "run_nvda.jsonl"

cli = typer.Typer(add_completion=False, no_args_is_help=True, help="Ripple API server and UI.")


@cli.command()
def serve(
    fakes: Annotated[bool, typer.Option(help="Run on the synthetic fakes.")] = False,
) -> None:
    settings = Settings()
    if fakes:
        settings = settings.model_copy(update={"use_fakes": True})
    configure_logging(settings)
    try:
        server = build_server(create_app(settings), settings.host, settings.port)
    except ContainerError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    get_logger("ripple_app").info(
        "serving", url=f"http://{settings.host}:{settings.port}", fakes=settings.use_fakes
    )
    server.run()


@cli.command("record-fixture")
def record_fixture(
    out: Annotated[Path, typer.Option(help="Where to write the event log.")] = DEFAULT_FIXTURE,
) -> None:
    from ripple_app.fixture_log import write_fixture

    count = write_fixture(out)
    typer.echo(f"Wrote {count} events to {out}")


def main() -> None:
    cli()
