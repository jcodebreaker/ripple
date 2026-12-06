import asyncio
from typing import TYPE_CHECKING, Annotated

import typer

from ripple_app.container import build_real_container
from ripple_contracts.settings import Settings

if TYPE_CHECKING:
    from ripple_research import ProfileServices

profile_cli = typer.Typer(
    add_completion=False, no_args_is_help=True, help="Company profiles and the living graph."
)


def services() -> "ProfileServices":
    found = build_real_container(Settings()).profiles
    if found is None:
        typer.echo("Profiles need the SQLite knowledge base and the EDGAR source.", err=True)
        raise typer.Exit(2)
    return found


def echo_report(entity_id: str, accession: str | None, facts: int, edges: list[str]) -> None:
    typer.echo(f"{entity_id}: filing {accession or '-'}, {facts} facts, {len(edges)} links")
    for edge_id in edges:
        typer.echo(f"  {edge_id}")


@profile_cli.command()
def build(
    entity_id: str,
    force: Annotated[bool, typer.Option("--force", help="Rebuild from the same filing.")] = False,
) -> None:
    from ripple_research.profile import build_profile

    report = asyncio.run(build_profile(services(), entity_id, force))
    echo_report(report.entity_id, report.accession, report.facts_written, report.edges_changed)
    if report.note:
        typer.echo(f"  note: {report.note}")


@profile_cli.command()
def poll() -> None:
    from ripple_research.profile import poll_filings

    for report in asyncio.run(poll_filings(services())):
        echo_report(report.entity_id, report.accession, report.facts_written, report.edges_changed)


@profile_cli.command()
def migrate() -> None:
    from ripple_research.profile import migrate_seed

    typer.echo(f"{migrate_seed(services())} records written")


@profile_cli.command(name="verify-graph")
def verify() -> None:
    from ripple_research.profile import verify_graph

    problems = verify_graph(services())
    for problem in problems:
        typer.echo(problem, err=True)
    if problems:
        raise typer.Exit(1)
    typer.echo("change log intact; every current version is explained")
