import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from ripple_data.errors import DataError
from ripple_data.sources.edgar import EdgarClient
from ripple_testing.data_http import edgar_client

NEW_YORK = ZoneInfo("America/New_York")
type Filing = tuple[str, str, str, str, str]
FILINGS: tuple[Filing, ...] = (
    ("0001045810-26-000001", "2026-12-07", "8-K", "a.htm", "2026-12-07 15:59:00"),
    ("0001045810-26-000002", "2026-12-07", "8-K", "b.htm", "2026-12-07 16:30:00"),
    ("0001045810-26-000003", "2026-12-08", "8-K", "c.htm", "2026-12-08 16:00:00"),
    ("0001045810-26-000004", "2026-12-08", "10-K", "d.htm", "2026-12-08 09:00:00"),
    ("0001045810-26-000005", "2026-12-09", "8-K", "e.htm", "2026-12-08 16:05:00"),
    ("0001045810-26-000006", "2026-12-08", "8-K", "f.htm", "2026-12-08 00:00:00"),
)
AROUND_DST: tuple[Filing, ...] = (
    ("0001045810-26-000011", "2026-10-30", "8-K", "g.htm", "2026-10-30 16:00:00"),
    ("0001045810-26-000012", "2026-10-30", "8-K", "h.htm", "2026-10-30 16:00:01"),
    ("0001045810-26-000013", "2026-11-02", "8-K", "i.htm", "2026-11-02 16:00:00"),
    ("0001045810-26-000014", "2026-11-02", "8-K", "j.htm", "2026-11-02 16:00:01"),
)


def _client(tmp_path: Path, filings: tuple[Filing, ...]) -> EdgarClient:
    recent = {
        "accessionNumber": [f[0] for f in filings],
        "filingDate": [f[1] for f in filings],
        "reportDate": ["" for _ in filings],
        "form": [f[2] for f in filings],
        "primaryDocument": [f[3] for f in filings],
    }
    body = {"cik": "1045810", "name": "NVIDIA CORP", "filings": {"recent": recent}}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "data.sec.gov":
            return httpx.Response(200, content=json.dumps(body).encode())
        accepted = next(f[4] for f in filings if f[0].replace("-", "") in request.url.path)
        page = f'<div class="infoHead">Accepted</div>\n <div class="info">{accepted}</div>'
        return httpx.Response(200, text=page)

    return edgar_client(tmp_path, respond)[0]


async def test_filings_between_uses_acceptance_time_in_new_york(tmp_path: Path) -> None:
    client = _client(tmp_path, FILINGS)
    start = datetime(2026, 12, 7, 16, 0, tzinfo=NEW_YORK)
    end = datetime(2026, 12, 8, 16, 0, tzinfo=NEW_YORK)
    hits = await client.filings_between(["1045810"], start, end, ["8-K", "6-K"])
    assert [h.url.rsplit("/", 1)[-1] for h in hits] == ["b.htm", "c.htm"]
    assert [h.accepted_at for h in hits] == [
        datetime(2026, 12, 7, 16, 30, tzinfo=NEW_YORK),
        datetime(2026, 12, 8, 16, 0, tzinfo=NEW_YORK),
    ]
    with pytest.raises(DataError, match="timezone-aware"):
        await client.filings_between(["1045810"], start.replace(tzinfo=None), end, ["8-K"])
    await client.aclose()


async def test_the_window_opens_after_four_and_closes_at_four_across_a_clock_change(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path, AROUND_DST)
    start = datetime(2026, 10, 30, 20, 0, tzinfo=UTC)
    end = datetime(2026, 11, 2, 21, 0, tzinfo=UTC)
    hits = await client.filings_between(["1045810"], start, end, ["8-K"])
    assert [h.url.rsplit("/", 1)[-1] for h in hits] == ["h.htm", "i.htm"]
    assert [h.accepted_at.utcoffset() for h in hits] == [
        datetime(2026, 10, 30, tzinfo=NEW_YORK).utcoffset(),
        datetime(2026, 11, 2, tzinfo=NEW_YORK).utcoffset(),
    ]
    await client.aclose()
