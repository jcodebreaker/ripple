import asyncio
import itertools
from pathlib import Path

import httpx
import pytest

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import ExternalSourceError
from ripple_data.errors import DisallowedUrlError
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_testing.data_http import edgar_client, page

FILING = "https://www.sec.gov/Archives/edgar/data/1045810/000104581024000029/nvda-20240128.htm"


async def test_company_irpages_store_as_company_ir(tmp_path: Path) -> None:
    client, _, _ = edgar_client(tmp_path, page)
    document, _ = await client.fetch("https://investor.nvidia.com/news/release.html")
    assert document.tier == SourceTier.COMPANY_IR
    assert document.publisher == "investor.nvidia.com"
    assert document.published_at is None
    await client.aclose()


async def test_redirects_inside_the_allow_list_are_followed_and_rate_limited(
    tmp_path: Path,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/news"):
            return httpx.Response(301, headers={"location": "/moved/release.html"})
        if request.url.path.startswith("/moved"):
            return httpx.Response(302, headers={"location": "https://investor.nvidia.com/r.html"})
        return page(request)

    client, recorder, _ = edgar_client(tmp_path, respond, rps=2.0)
    start = "https://investor.nvidia.com/news/release"
    document, _ = await client.fetch(start)
    assert document.url == "https://investor.nvidia.com/r.html"
    assert document.tier == SourceTier.COMPANY_IR
    assert client.requests == len(recorder.requests) == 3
    assert min(b - a for a, b in itertools.pairwise(recorder.times)) >= 0.5 - 1e-9
    again, _ = await client.fetch(start)
    assert again == document
    assert len(recorder.requests) == 3
    await client.aclose()


async def test_redirect_off_the_allow_list_is_refused_and_nothing_stored(
    tmp_path: Path,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.sec.gov":
            return httpx.Response(302, headers={"location": "https://evil.example.net/x.htm"})
        return httpx.Response(200, text="<p>attacker content</p>")

    client, recorder, _ = edgar_client(tmp_path, respond)
    with pytest.raises(DisallowedUrlError):
        await client.fetch(FILING)
    with pytest.raises(DisallowedUrlError):
        await client.fetch("http://www.sec.gov/plain-http.htm")
    with pytest.raises(DisallowedUrlError):
        await client.fetch("https://example.com/notes.txt")
    assert [r.url.host for r in recorder.requests] == ["www.sec.gov"]
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    assert kb.connection.execute("SELECT COUNT(*) FROM document").fetchone()[0] == 0
    assert kb.connection.execute("SELECT COUNT(*) FROM fetch_cache").fetchone()[0] == 0
    kb.close()
    await client.aclose()


async def test_redirect_loops_stop(tmp_path: Path) -> None:
    client, recorder, _ = edgar_client(
        tmp_path, lambda r: httpx.Response(302, headers={"location": FILING})
    )
    with pytest.raises(ExternalSourceError):
        await client.fetch(FILING)
    assert len(recorder.requests) == 6
    await client.aclose()


async def test_retry_after_pauses_every_caller(tmp_path: Path) -> None:
    base = "https://www.sec.gov/Archives/edgar/data/1/000000000000000001/"
    limited = {"done": False}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("-index.htm"):
            return httpx.Response(404)
        if request.url.path.endswith("a.htm") and not limited["done"]:
            limited["done"] = True
            return httpx.Response(429, headers={"retry-after": "60"})
        return page(request)

    client, recorder, _ = edgar_client(tmp_path, respond, rps=2.0)
    await asyncio.gather(*(client.fetch(base + n) for n in ("a.htm", "b.htm", "c.htm", "d.htm")))
    statuses = [r.url.path.rsplit("/", 1)[-1] for r in recorder.requests]
    hit = statuses.index("a.htm")
    after = recorder.times[hit + 1 :]
    assert after
    assert min(after) >= recorder.times[hit] + 60 - 1e-9
    assert min(b - a for a, b in itertools.pairwise(recorder.times)) >= 0.5 - 1e-9
    await client.aclose()


async def test_redirect_without_location_fails_at_once(tmp_path: Path) -> None:
    client, recorder, _ = edgar_client(tmp_path, lambda r: httpx.Response(302))
    with pytest.raises(ExternalSourceError, match="without a Location"):
        await client.fetch(FILING)
    assert len(recorder.requests) == 1
    await client.aclose()
