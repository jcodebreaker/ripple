import asyncio
import uuid
from pathlib import Path
from typing import Annotated

import typer

from ripple_contracts.models import RunRequest
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase, Orchestrator
from ripple_contracts.settings import Settings
from ripple_research import create_orchestrator

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def main_callback() -> None:
    return None


def fake_services(settings: Settings) -> tuple[KnowledgeBase, Engine, FilingSource]:
    from ripple_contracts.testing import FakeEngine, FakeFilingSource, InMemoryKB

    return InMemoryKB(), FakeEngine(), FakeFilingSource(settings.docs_dir)


def real_services(settings: Settings) -> tuple[KnowledgeBase, Engine, FilingSource]:
    from ripple_data import open_filing_source, open_kb
    from ripple_engine import create_engine

    return open_kb(settings), create_engine(), open_filing_source(settings)


def build(settings: Settings, fakes: bool) -> Orchestrator:
    kb, engine, filings = fake_services(settings) if fakes else real_services(settings)
    return create_orchestrator(kb, engine, filings, settings)


async def stream(orchestrator: Orchestrator, question: str, jsonl: Path | None) -> None:
    request = RunRequest(run_id="run_" + uuid.uuid4().hex[:12], question=question)
    lines: list[str] = []
    async for event in orchestrator.run(request):
        line = event.model_dump_json()
        lines.append(line)
        typer.echo(line)
    if jsonl is not None:
        jsonl.write_text("\n".join(lines) + "\n", "utf-8")


@app.command()
def run(
    question: str,
    offline: Annotated[bool, typer.Option("--offline", help="Replay recorded fixtures.")] = False,
    jsonl: Annotated[Path | None, typer.Option("--jsonl", help="Write events here.")] = None,
    fakes: Annotated[bool, typer.Option("--fakes", help="Use the in-memory fakes.")] = False,
) -> None:
    settings = Settings()
    if offline:
        settings = settings.model_copy(update={"research_mode": "offline"})
    orchestrator = build(settings, fakes or settings.use_fakes)
    asyncio.run(stream(orchestrator, question, jsonl))


def main() -> None:
    app()
