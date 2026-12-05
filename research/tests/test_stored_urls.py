import json

from ripple_contracts.evidence import fetch_allowed, tier_from_url
from ripple_research.testing import FIXTURES

SEED_DOCUMENTS = FIXTURES.parents[1] / "data" / "seed" / "documents.jsonl"
STORED_URLS = 141


def _walk(node: object, found: list[tuple[str, str | None]]) -> None:
    if isinstance(node, dict):
        url, tier = node.get("url"), node.get("tier")
        if isinstance(url, str):
            found.append((url, tier if isinstance(tier, str) else None))
        for value in node.values():
            _walk(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, found)


def stored_urls() -> list[tuple[str, str | None]]:
    found: list[tuple[str, str | None]] = []
    for line in SEED_DOCUMENTS.read_text().splitlines():
        _walk(json.loads(line), found)
    for manifest in sorted(FIXTURES.glob("*/manifest.json")):
        _walk(json.loads(manifest.read_text()), found)
    return found


def test_every_stored_url_stays_allowed_at_its_stored_tier() -> None:
    found = stored_urls()
    assert len(found) >= STORED_URLS
    refused = [url for url, _ in found if not fetch_allowed(url)]
    moved = [url for url, tier in found if tier is not None and tier_from_url(url).value != tier]
    assert (refused, moved) == ([], [])
