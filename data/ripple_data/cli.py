import asyncio
from pathlib import Path
from typing import Annotated

import typer

from ripple_contracts.errors import RippleError
from ripple_contracts.settings import Settings
from ripple_data.build import SEED_DIR, run_build
from ripple_data.factory import open_edgar, open_sqlite_kb
from ripple_data.kb.stats import collect_stats, render_stats
from ripple_data.killtest.judged_commands import (
    detect_tickets,
    freeze_judge,
    score_judged_offline,
)
from ripple_data.killtest.judged_offline import GAUGE, PILOT, OfflineSet
from ripple_data.killtest.markdown import verdict_paragraph
from ripple_data.killtest.runner import freeze_forward_amendment, run_killtest
from ripple_data.logs import configure_logging
from ripple_data.seeding.files import SeedFiles
from ripple_data.seeding.lock import extend_lock
from ripple_data.seeding.snapshot import snapshot_seed
from ripple_data.seeding.verify import verify_seed
from ripple_data.sources.yfinance_source import YFinanceSource
from ripple_data.world.cli import world_build_command, world_catalogue_command
from ripple_data.worldreplay.cli import world_replay_command, world_replay_freeze_command

REPORT_DIR = Path(__file__).resolve().parent.parent / "reports"

app = typer.Typer(no_args_is_help=True, add_completion=False)
app.command("world-build")(world_build_command)
app.command("world-catalogue")(world_catalogue_command)
app.command("world-replay")(world_replay_command)
app.command("world-replay-freeze")(world_replay_freeze_command)


def _settings() -> Settings:
    settings = Settings()
    configure_logging(settings)
    return settings


def _fail(error: RippleError) -> typer.Exit:
    typer.echo(f"error: {error}", err=True)
    return typer.Exit(code=1)


@app.command()
def build(
    offline: Annotated[bool, typer.Option(help="Rebuild from seed files without network.")] = False,
    refresh_prices: Annotated[bool, typer.Option(help="Download prices again.")] = False,
) -> None:
    settings = _settings()
    source = None if offline else YFinanceSource()
    try:
        summary = run_build(settings, source=source, refresh=refresh_prices)
    except RippleError as error:
        raise _fail(error) from error
    typer.echo(f"seed: {summary.seed}")
    typer.echo(f"price bars written: {summary.bars_written}")
    typer.echo(f"market states: {summary.market_states}")
    typer.echo(f"events with reactions: {summary.events_with_reactions}")
    for item in summary.skipped:
        typer.echo(f"skipped: {item}")


@app.command("verify-seed")
def verify_seed_command() -> None:
    _settings()
    report = verify_seed(SeedFiles(SEED_DIR))
    for name, value in report.counts.items():
        typer.echo(f"{name}: {value}")
    for problem in report.problems:
        typer.echo(f"problem: {problem}", err=True)
    for item in report.pending:
        typer.echo(f"pending P36, allowed by the seed rule P42: {item}", err=True)
    for item in report.unlocked:
        typer.echo(f"not yet locked, run lock-seed: {item}", err=True)
    if not report.ok:
        raise typer.Exit(code=1)
    typer.echo("seed ok")


@app.command("lock-seed")
def lock_seed_command(
    init: Annotated[bool, typer.Option(help="Start a new lock chain.")] = False,
) -> None:
    _settings()
    files = SeedFiles(SEED_DIR)
    try:
        added, head = extend_lock(files.root, files.edges(), init=init)
    except ValueError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"locked {added} new edge versions")
    typer.echo(f"new lock head, pin it as LOCK_HEAD in seeding/lock.py: {head}")


def _comparison_lines(label: str, block: object) -> list[str]:
    body = block if isinstance(block, dict) else {}
    lines = []
    for model, found in (body.get("comparisons") or {}).items():
        c = found if isinstance(found, dict) else {}
        verdict = c.get("verdict", c.get("running"))
        lines.append(
            f"{label} {model} vs B1: {verdict} gain={c.get('spearman_gain_over_b1')} "
            f"P={c.get('bootstrap_p_better')} interval={c.get('bootstrap_gain_interval_95')} "
            f"ndcg={c.get('ndcg10')} ndcg_b1={c.get('ndcg10_b1')} "
            f"placebo_mean={c.get('placebo_mean_gain')} placebo_p95={c.get('placebo_p95_gain')} "
            f"p_placebo={c.get('p_placebo')}"
            + (f" p_matched={c.get('p_matched')}" if "p_matched" in c else "")
        )
    result = body.get("result") if isinstance(body.get("result"), dict) else {}
    if isinstance(result, dict):
        lines.append(
            f"{label} days={result.get('n_days')} spearman={result.get('mean_spearman')} "
            f"ndcg={result.get('mean_ndcg10')}"
        )
    return lines


@app.command()
def killtest(
    holdout: Annotated[
        bool, typer.Option(help="Score the holdout once (refused if already scored).")
    ] = False,
    freeze_forward: Annotated[
        bool,
        typer.Option(help="Freeze the forward set once, after the holdout (refused if frozen)."),
    ] = False,
) -> None:
    settings = _settings()
    try:
        body = run_killtest(
            settings, SEED_DIR, REPORT_DIR, holdout=holdout, freeze_forward=freeze_forward
        )
    except RippleError as error:
        raise _fail(error) from error
    typer.echo(verdict_paragraph(body))
    stored = body.get("holdout")
    if isinstance(stored, dict):
        for line in _comparison_lines("holdout", stored.get("block")):
            typer.echo(line)
    for line in _comparison_lines("development (exploratory)", body.get("development_exploratory")):
        typer.echo(line)
    for line in _comparison_lines("forward", body.get("forward")):
        typer.echo(line)
    forward = body.get("forward") if isinstance(body.get("forward"), dict) else {}
    if isinstance(forward, dict):
        typer.echo(f"forward range test: {forward.get('range_test')}")
        if forward.get("status"):
            typer.echo(f"forward: {forward.get('status')}")
    amendment = body.get("forward_v2_2") if isinstance(body.get("forward_v2_2"), dict) else {}
    if isinstance(amendment, dict) and amendment:
        typer.echo(f"forward v2.2 option A: {amendment.get('option_a_status')}")
        typer.echo(f"forward v2.2 sector ranges: {amendment.get('sector_range_label_status')}")
    typer.echo(judged_line(body.get("forward_judged")))
    typer.echo(f"report: {REPORT_DIR / 'kill_test.md'}")


def judged_line(block: object) -> str:
    body = block if isinstance(block, dict) else {}
    status = body.get("status")
    if status:
        return f"arm J: {status}"
    return f"arm J: {body.get('informed_days', 0)} informed days scored"


@app.command("freeze-judge")
def freeze_judge_command(
    judge_manifest: Annotated[Path, typer.Option(help="JSON judge manifest from research.")],
    candidate: Annotated[
        bool, typer.Option(help="Write the replaceable candidate manifest, not the final one.")
    ] = False,
) -> None:
    _settings()
    try:
        found = freeze_judge(REPORT_DIR, judge_manifest, candidate)
    except RippleError as error:
        raise _fail(error) from error
    if candidate:
        typer.echo(f"candidate judge manifest written: {found}")
    else:
        typer.echo(f"arm J registered; pin JUDGED_HEADER {found} in judged_store.py")


@app.command("forward-detect")
def forward_detect(
    pilot: Annotated[bool, typer.Option(help="Write tickets for the eight pilot days.")] = False,
) -> None:
    settings = _settings()
    try:
        written = detect_tickets(settings, SEED_DIR, pilot)
    except RippleError as error:
        raise _fail(error) from error
    for path in written:
        typer.echo(f"ticket: {path}")
    typer.echo(f"tickets written: {len(written)}")


def _offline(chosen: OfflineSet) -> None:
    settings = _settings()
    try:
        body = score_judged_offline(settings, SEED_DIR, REPORT_DIR, chosen)
    except RippleError as error:
        raise _fail(error) from error
    typer.echo(str(body.get("heading")))
    days = body.get("days")
    typer.echo(
        f"days: {len(days) if isinstance(days, list) else 0}; summary: {body.get('summary')}"
    )


@app.command("killtest-pilot")
def killtest_pilot() -> None:
    _offline(PILOT)


@app.command("killtest-gauge")
def killtest_gauge() -> None:
    _offline(GAUGE)


@app.command("freeze-forward-v2-2")
def freeze_forward_v2_2() -> None:
    settings = _settings()
    try:
        digest = freeze_forward_amendment(settings, SEED_DIR, REPORT_DIR)
    except RippleError as error:
        raise _fail(error) from error
    typer.echo(f"forward v2.2 registered; pin AMENDMENT_HEADER {digest} in amendment_store.py")


@app.command()
def stats() -> None:
    settings = _settings()
    kb = open_sqlite_kb(settings)
    try:
        for line in render_stats(collect_stats(kb.connection)):
            typer.echo(line)
    finally:
        kb.close()


@app.command("snapshot-seed")
def snapshot_seed_command() -> None:
    settings = _settings()

    async def run() -> int:
        client = open_edgar(settings)
        try:
            return len(await snapshot_seed(SeedFiles(SEED_DIR), client.fetch))
        finally:
            await client.aclose()

    try:
        count = asyncio.run(run())
    except RippleError as error:
        raise _fail(error) from error
    typer.echo(f"snapshotted {count} documents")


def main() -> None:
    app()
