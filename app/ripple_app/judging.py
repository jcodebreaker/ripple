import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, cast

import typer

from ripple_contracts.judgement import FreezeManifest
from ripple_contracts.settings import Settings

if TYPE_CHECKING:
    from ripple_research.judge import DayReport, Ticket
    from ripple_research.judge.pack import HubDayFilings
    from ripple_research.judge.pilot import DayMode

TicketsOption = Annotated[Path, typer.Option("--tickets", help="Directory of day tickets.")]
OutOption = Annotated[
    Path,
    typer.Option("--out", help="Directory for sealed judgements; the probe record goes beside it."),
]
ManifestOption = Annotated[
    Path, typer.Option("--manifest", help="Frozen pre-registration manifest (JSON).")
]


def read_freeze(path: Path) -> FreezeManifest:
    try:
        return FreezeManifest.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError) as error:
        typer.echo(f"cannot read the frozen manifest: {error}", err=True)
        raise typer.Exit(2) from error


def echo_report(report: "DayReport") -> None:
    for day in report.days:
        typer.echo(
            f"{day.name}: {day.links} links, {day.rejected} rejected, {day.neutral} neutral, "
            f"{day.calls} calls, ${day.cost_usd:.2f}"
        )
    if report.probed:
        typer.echo(
            f"recall probe: {report.hits} of {report.probed} days remembered, "
            f"${report.probe_cost_usd:.2f}"
        )


async def run(
    tickets: list["Ticket"], out: Path, freeze: FreezeManifest, mode: "DayMode", probe: bool
) -> "DayReport":
    from ripple_data import filing_window, open_filing_source, open_kb
    from ripple_engine import SHIPPED_REGISTRY
    from ripple_research.backends.live import LiveBackend
    from ripple_research.clock import SystemClock
    from ripple_research.judge import RECALL_PROBE_FILE, DayServices, SealWriter, run_days
    from ripple_research.judge.pack import phi_sign
    from ripple_research.run.mode import anthropic_credentials_present
    from ripple_research.run.setup import default_client

    settings = Settings()
    if not anthropic_credentials_present():
        typer.echo("The link judge needs Anthropic credentials.", err=True)
        raise typer.Exit(2)
    filings = open_filing_source(settings)
    if filing_window(filings) is None:
        typer.echo("The filing source cannot list filings by acceptance time yet.", err=True)
        raise typer.Exit(2)
    kb = open_kb(settings)
    client = default_client()
    backend = LiveBackend(client, SystemClock())
    try:
        created = (await client.models.retrieve(freeze.judge.model)).created_at
        params = kb.model_params()
        services = DayServices(
            graph=kb,
            filings=cast("HubDayFilings", filings),
            backend=backend,
            clock=SystemClock(),
            sign_rules={k.id: k.sign for k in SHIPPED_REGISTRY.link_kinds},
            baseline_signs={t.hub: phi_sign(params, t.hub) for t in tickets},
            freeze=freeze,
            model_created_at=created,
        )
        record = out.parent / RECALL_PROBE_FILE
        return await run_days(services, tickets, SealWriter(out), mode, probe, record)
    finally:
        await backend.aclose()


def run_mode(tickets: Path, out: Path, manifest: Path, mode: "DayMode", probe: bool) -> None:
    from ripple_research.judge import read_tickets

    freeze = read_freeze(manifest)
    report = asyncio.run(run(read_tickets(tickets), out, freeze, mode, probe))
    echo_report(report)
    if report.contaminated:
        typer.echo("the recall probe found the model remembers these days; nothing judged")
        raise typer.Exit(1)
    defects = report.defects()
    for defect in defects:
        typer.echo(f"defect: {defect}", err=True)
    if defects:
        raise typer.Exit(1)


def judge_pilot(
    tickets: TicketsOption,
    out: OutOption,
    manifest: ManifestOption,
    no_probe: Annotated[bool, typer.Option("--no-probe", help="Skip the recall probe.")] = False,
) -> None:
    run_mode(tickets, out, manifest, "pilot", not no_probe)


def judge_gauge(tickets: TicketsOption, out: OutOption, manifest: ManifestOption) -> None:
    run_mode(tickets, out, manifest, "gauge", False)
