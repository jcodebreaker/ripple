from collections.abc import Awaitable, Callable

import structlog

from ripple_contracts.evidence import find_span
from ripple_contracts.models import Document
from ripple_data.documents import storage_path_for, text_sha256
from ripple_data.errors import SeedInvalidError
from ripple_data.seeding.files import SeedDocument, SeedFiles, quotes_by_url
from ripple_data.seeding.redact import redact

CONTEXT_CHARS = 2000
SEPARATOR = "\n\n[...]\n\n"

type Fetch = Callable[[str], Awaitable[tuple[Document, str]]]

log = structlog.get_logger("ripple_data.snapshot")


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def trim(text: str, quotes: list[str], url: str) -> str:
    spans = []
    for quote in quotes:
        found = find_span(text, quote)
        if found is None:
            raise SeedInvalidError(f"quote not found in {url}: {quote[:80]}")
        spans.append((max(0, found[0] - CONTEXT_CHARS), min(len(text), found[1] + CONTEXT_CHARS)))
    return SEPARATOR.join(text[start:end] for start, end in _merge(spans))


async def snapshot_seed(files: SeedFiles, fetch: Fetch) -> list[SeedDocument]:
    wanted = quotes_by_url(files.edges(), files.events())
    metadata = {d.url: d for d in files.documents()}
    missing = sorted(set(wanted) - set(metadata))
    if missing:
        raise SeedInvalidError(f"documents.jsonl lacks metadata for {', '.join(missing)}")
    files.docs_dir.mkdir(parents=True, exist_ok=True)
    result = []
    for url in sorted(wanted):
        document, text = await fetch(url)
        stored = trim(redact(text), wanted[url], url)
        digest = text_sha256(stored)
        storage_path_for(files.docs_dir, digest).write_text(stored, "utf-8")
        update = {"sha256": digest, "fetched_at": document.fetched_at}
        result.append(metadata[url].model_copy(update=update))
        log.info("snapshot_document", url=url, chars=len(stored))
    _remove_orphans(files, {d.sha256 for d in result})
    files.write_documents(result)
    return result


def _remove_orphans(files: SeedFiles, keep: set[str | None]) -> None:
    for path in files.docs_dir.glob("*.txt"):
        if path.stem not in keep:
            path.unlink()
