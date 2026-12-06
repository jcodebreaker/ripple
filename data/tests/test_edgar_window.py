import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from ripple_testing.data_http import edgar_client

NEW_YORK = ZoneInfo("America/New_York")
FILINGS = (
    ("0001045810-26-000001", "2026-12-07", "8-K", "a.htm", "2026-12-07 15:59:00"),
    ("0001045810-26-000002", "2026-12-07", "8-K", "b.htm", "2026-12-07 16:30:00"),
    ("0001045810-26-000003", "2026-12-08", "8-K", "c.htm", "2026-12-08 16:00:00"),
    ("0001045810-26-000004", "2026-12-08", "10-K", "d.htm", "2026-12-08 09:00:00"),
    ("0001045810-26-000005", "2026-12-09", "8-K", "e.htm", "2026-12-08 16:05:00"),
)


def _submissions() -> bytes:
    recent = {
        "accessionNumber": [f[0] for f in FILINGS],
        "filingDate": [f[1] for f in FILINGS],
        "reportDate": ["" for _ in FILINGS],
        "form": [f[2] for f in FILINGS],
        "primaryDocument": [f[3] for f in FILINGS],
    }
    body = {"cik": "1045810", "name": "NVIDIA CORP", "filings": {"recent": recent}}
    return json.dumps(body).encode()


def _index(path: str) -> str:
    accepted = next(f[4] for f in FILINGS if f[0].replace("-", "") in path)
    return f'<div class="infoHead">Accepted</div>\n <div class="info">{accepted}</div>'


async def test_filings_between_uses_acceptance_time_in_new_york(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "data.sec.gov":
            return httpx.Response(200, content=_submissions())
        return httpx.Response(200, text=_index(request.url.path))

    client, _, _ = edgar_client(tmp_path, respond)
    start = datetime(2026, 12, 7, 16, 0, tzinfo=NEW_YORK)
    end = datetime(2026, 12, 8, 16, 0, tzinfo=NEW_YORK)
    hits = await client.filings_between(["1045810"], start, end, ["8-K", "6-K"])
    assert [h.url.rsplit("/", 1)[-1] for h in hits] == ["b.htm", "c.htm"]
    assert [h.accepted_at for h in hits] == [
        datetime(2026, 12, 7, 16, 30, tzinfo=NEW_YORK),
        datetime(2026, 12, 8, 16, 0, tzinfo=NEW_YORK),
    ]
    assert all(h.accepted_at.tzinfo is not None for h in hits)
    await client.aclose()
