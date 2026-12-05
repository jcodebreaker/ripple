import itertools
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from ripple_contracts.enums import SourceTier
from ripple_contracts.errors import ExternalSourceError, ValidationFailed
from ripple_contracts.settings import Settings
from ripple_data.errors import SourceBlockedError
from ripple_data.factory import open_edgar
from ripple_data.sources.clock import SystemClock
from ripple_data.sources.edgar import index_url
from ripple_data.sources.edgar_index import accepted_in, filing_date_in
from ripple_data.sources.html_text import html_to_text
from ripple_data.sources.rate_limit import TokenBucket
from ripple_data.sources.sec_http import retry_after_s
from ripple_data.testing_http import VirtualClock, edgar_client, page

FIXTURES = Path(__file__).parent / "fixtures"
FILING = "https://www.sec.gov/Archives/edgar/data/1045810/000104581024000029/nvda-20240128.htm"

INDEX = "0001045810-24-000029-index.htm"


def _index_page(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith(INDEX):
        return httpx.Response(
            200,
            text='<div class="infoHead">Filing Date</div>\n <div class="info">2024-02-21</div>'
            '<div class="infoHead">Accepted</div>\n <div class="info">2024-02-21 16:36:57</div>',
        )
    return page(request)


async def test_rate_limit_never_exceeded(tmp_path: Path) -> None:
    client, recorder, _ = edgar_client(tmp_path, page, rps=8.0)
    for i in range(40):
        await client.fetch(f"{FILING}?n={i}")
    times = recorder.times
    assert len(times) == 41
    for start in times:
        assert sum(1 for t in times if start <= t < start + 1.0) <= 8
    assert min(b - a for a, b in itertools.pairwise(times)) >= 1 / 8 - 1e-9
    await client.aclose()


async def test_user_agent_cache_and_filing_date_backfill(tmp_path: Path) -> None:
    client, recorder, _ = edgar_client(tmp_path, _index_page)
    document, text = await client.fetch(FILING)
    again, same = await client.fetch(FILING)
    assert [r.url.path.rsplit("/", 1)[-1] for r in recorder.requests] == [
        "nvda-20240128.htm",
        INDEX,
    ]
    assert recorder.requests[0].headers["User-Agent"] == Settings().sec_user_agent
    assert "foundry partner is TSMC" in text
    assert (again, same) == (document, text)
    assert document.tier == SourceTier.FILING
    assert document.published_at == date(2024, 2, 21)
    times = await client.filing_times(FILING)
    assert times.accepted == datetime(2024, 2, 21, 16, 36, 57, tzinfo=ZoneInfo("America/New_York"))
    assert client.requests == 2
    await client.aclose()


async def test_filing_date_lookup_failures_leave_it_empty(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(INDEX):
            return httpx.Response(404)
        return page(request)

    client, _, _ = edgar_client(tmp_path, respond)
    document, _ = await client.fetch(FILING)
    assert document.published_at is None
    assert await client.filing_date("https://www.sec.gov/cgi-bin/browse-edgar") is None
    assert await client.filing_date("https://investor.nvidia.com/x") is None
    assert filing_date_in('Filing Date</div><div class="info">2024-13-99<') is None
    assert filing_date_in("nothing") is None
    assert accepted_in("nothing") is None
    assert accepted_in('Accepted</div><div class="info">2024-02-30 10:00:00<') is None
    await client.aclose()


async def test_search_and_submissions_parse_recorded_responses(tmp_path: Path) -> None:
    search = (FIXTURES / "edgar_search.json").read_bytes()
    submissions = (FIXTURES / "edgar_submissions.json").read_bytes()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "efts.sec.gov":
            return httpx.Response(200, content=search)
        if request.url.host == "data.sec.gov":
            return httpx.Response(200, content=submissions)
        return page(request)

    client, recorder, _ = edgar_client(tmp_path, respond)
    hits = await client.search('"CoWoS"', ["10-K"], ["1045810"], limit=5)
    assert [h.form_type for h in hits] == ["10-K", "10-K"]
    assert hits[1].url == FILING
    assert hits[1].filed_at == date(2024, 2, 21)
    query = recorder.requests[0].url.params
    assert query["ciks"] == "0001045810"
    assert query["forms"] == "10-K"
    document, _ = await client.fetch(FILING)
    assert document.form_type == "10-K"
    assert document.published_at == date(2024, 2, 21)
    assert len(recorder.requests) == 2
    filings = await client.submissions("1045810")
    assert filings.name.startswith("NVIDIA")
    assert len(filings.filings.recent.form) == 3
    assert await client.search("x", [], [], limit=0) == []
    await client.aclose()


async def test_backoff_on_429_then_success(tmp_path: Path) -> None:
    statuses = iter([429, 503, 200])

    def respond(request: httpx.Request) -> httpx.Response:
        status = next(statuses, 200)
        return page(request) if status == 200 else httpx.Response(status)

    client, _, clock = edgar_client(tmp_path, respond)
    await client.fetch(FILING)
    assert [s for s in clock.sleeps if s >= 1.0] == [1.0, 2.0]
    await client.aclose()


async def test_backoff_honours_retry_after(tmp_path: Path) -> None:
    replies = iter(
        [
            httpx.Response(429, headers={"retry-after": "7"}),
            httpx.Response(503, headers={"retry-after": "Fri, 04 Dec 2026 00:00:20 GMT"}),
            httpx.Response(429, headers={"retry-after": "soon"}),
        ]
    )

    def respond(request: httpx.Request) -> httpx.Response:
        return next(replies, None) or page(request)

    client, _, clock = edgar_client(tmp_path, respond)
    await client.fetch(FILING)
    waits = [s for s in clock.sleeps if s >= 1.0]
    assert waits[0] == 7.0
    assert waits[1] == pytest.approx(20.0 - 7.125, abs=0.2)
    assert waits[2] == 4.0
    await client.aclose()


def test_retry_after_parsing() -> None:
    clock = VirtualClock()
    assert retry_after_s(httpx.Response(429), clock) is None
    assert retry_after_s(httpx.Response(429, headers={"retry-after": "999"}), clock) == 120.0
    naive = httpx.Response(429, headers={"retry-after": "Fri, 04 Dec 2026 00:00:20 -0000"})
    assert retry_after_s(naive, clock) is None
    past = httpx.Response(429, headers={"retry-after": "Thu, 03 Dec 2026 00:00:20 GMT"})
    assert retry_after_s(past, clock) == 0.0


async def test_gives_up_after_repeated_429_without_a_final_sleep(tmp_path: Path) -> None:
    client, recorder, clock = edgar_client(tmp_path, lambda r: httpx.Response(429))
    with pytest.raises(ExternalSourceError):
        await client.fetch(FILING)
    assert len(recorder.requests) == 6
    assert [s for s in clock.sleeps if s >= 1.0] == [1.0, 2.0, 4.0, 8.0, 16.0]
    await client.aclose()


async def test_hard_stop_after_three_403(tmp_path: Path) -> None:
    client, recorder, _ = edgar_client(tmp_path, lambda r: httpx.Response(403))
    for i in range(3):
        with pytest.raises(ExternalSourceError):
            await client.fetch(f"{FILING}?n={i}")
    with pytest.raises(SourceBlockedError):
        await client.fetch(f"{FILING}?n=9")
    assert len(recorder.requests) == 3
    await client.aclose()


async def test_http_errors_and_plain_text(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("missing.htm"):
            return httpx.Response(404)
        if request.url.path.endswith("broken.htm"):
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, content=b"plain  text", headers={"content-type": "text/plain"})

    client, _, _ = edgar_client(tmp_path, respond)
    with pytest.raises(ExternalSourceError):
        await client.fetch("https://www.sec.gov/missing.htm")
    with pytest.raises(ExternalSourceError):
        await client.fetch("https://www.sec.gov/broken.htm")
    document, text = await client.fetch("https://www.sec.gov/files/notes.txt")
    assert text == "plain  text"
    assert document.published_at is None
    await client.aclose()


def test_bucket_validation_and_index_url() -> None:
    with pytest.raises(ValidationFailed):
        TokenBucket(0, SystemClock())
    assert index_url(FILING) == (
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581024000029/" + INDEX
    )


async def test_factory_client_closes_its_knowledge_base(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "f.db", docs_dir=tmp_path / "docs")
    client = open_edgar(settings)
    await client.aclose()
    await client.aclose()


async def test_system_clock() -> None:
    clock = SystemClock()
    before = clock.monotonic()
    await clock.sleep(0)
    assert clock.monotonic() >= before
    assert clock.now().tzinfo is not None


def test_html_to_text_keeps_visible_text() -> None:
    markup = (
        b"<html><head><title>T</title><style>p{}</style></head><body>"
        b"<p>First\xc2\xa0paragraph.</p><div style='display:none'>hidden</div>"
        b"<table><tr><td>a</td><td>b</td></tr></table><script>x()</script>"
        b"<!-- note --><p>Last</p></body></html>"
    )
    text = html_to_text(markup)
    assert "First paragraph." in text
    assert "hidden" not in text
    assert "x()" not in text
    assert "a b" in text
    assert text.endswith("Last\n")
    assert "caf" in html_to_text(b"<p>caf\xe9 latin-1</p>")
