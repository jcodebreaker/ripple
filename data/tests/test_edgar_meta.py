import asyncio
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from ripple_data.sources.edgar_index import filing_meta_in
from ripple_testing.data_http import edgar_client, page

FOLDER = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/"
NVDA = FOLDER.format(cik=1045810, folder="000104581024000029")
TSM = FOLDER.format(cik=1046179, folder="000104617925000012")
FMR = FOLDER.format(cik=315066, folder="000031506601000613")


def _company(name: str, role: str, cik: str) -> str:
    return (
        f'<span class="companyName">{name} ({role})\n <acronym title="Central Index Key">CIK'
        f'</acronym>: <a href="/cgi-bin/browse-edgar?CIK={cik}">{cik} (see all company filings)'
        "</a></span>"
    )


def _row(path: str, kind: str, viewer: bool = False, about: str = "Document") -> str:
    href = f"/ix?doc={path}" if viewer else path
    return (
        f'<tr><td scope="row">1</td><td scope="row">{about}</td><td scope="row">'
        f'<a href="{href}">{path.rsplit("/", 1)[-1]}</a></td><td scope="row">{kind}</td>'
        '<td scope="row">100</td></tr>'
    )


def index_page(
    form: str,
    rows: list[str],
    companies: list[str],
    period: str | None,
    accepted: str = "2025-04-17 06:05:09",
) -> str:
    info = (
        '<div class="infoHead">Filing Date</div>\n <div class="info">2025-04-17</div>'
        f'<div class="infoHead">Accepted</div>\n <div class="info">{accepted}</div>'
    )
    if period is not None:
        info += f'<div class="infoHead">Period of Report</div>\n <div class="info">{period}</div>'
    return (
        f'<div id="formName">\n <strong>Form {form}</strong> - Report</div>{info}'
        f'<table class="tableFile" summary="Document Format Files"><tr><th>Seq</th></tr>'
        f"{''.join(rows)}</table>{''.join(companies)}"
    )


NVDA_PAGE = index_page(
    "10-K",
    [
        _row("/Archives/edgar/data/1045810/000104581024000029/nvda-20240128.htm", "10-K", True),
        _row("/Archives/edgar/data/1045810/000104581024000029/ex99.htm", "EX-99.1"),
    ],
    [_company("NVIDIA CORP", "Filer", "0001045810")],
    "2024-01-28",
)


def test_primary_document_and_exhibit() -> None:
    primary = filing_meta_in(NVDA_PAGE, NVDA + "nvda-20240128.htm")
    assert primary is not None
    assert (primary.form_type, primary.document_type) == ("10-K", "10-K")
    assert (primary.registrant_cik, primary.registrant_name) == ("0001045810", "NVIDIA CORP")
    assert primary.filed == date(2025, 4, 17)
    assert primary.accepted_at == datetime(
        2025, 4, 17, 6, 5, 9, tzinfo=ZoneInfo("America/New_York")
    )
    assert primary.period_of_report == date(2024, 1, 28)
    exhibit = filing_meta_in(NVDA_PAGE, NVDA + "ex99.htm")
    assert exhibit is not None
    assert (exhibit.form_type, exhibit.document_type) == ("10-K", "EX-99.1")
    assert filing_meta_in(NVDA_PAGE, NVDA + "not-listed.htm") is None


def test_twenty_f_without_a_period_of_report() -> None:
    body = index_page(
        "20-F",
        [_row("/Archives/edgar/data/1046179/000104617925000012/tsm-20241231.htm", "20-F")],
        [_company("TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", "Filer", "0001046179")],
        None,
    )
    meta = filing_meta_in(body, TSM + "tsm-20241231.htm")
    assert meta is not None
    assert (meta.form_type, meta.document_type) == ("20-F", "20-F")
    assert meta.period_of_report is None


def test_subject_company_filing_names_the_filer_as_registrant() -> None:
    body = index_page(
        "SC 13G/A",
        [
            _row("/Archives/edgar/data/315066/000031506601000613/0001.txt", "SC 13G/A"),
            _row(
                "/Archives/edgar/data/315066/000031506601000613/full.txt",
                "&nbsp;",
                about="Complete submission text file",
            ),
        ],
        [
            _company("NVIDIA CORP/CA", "Subject", "0001045810"),
            _company("FMR CORP", "Filed by", "0000315066"),
        ],
        None,
        accepted="2001-02-14 00:00:00",
    )
    meta = filing_meta_in(body, FMR + "0001.txt")
    assert meta is not None
    assert (meta.registrant_cik, meta.registrant_name) == ("0000315066", "FMR CORP")
    full = filing_meta_in(body, FMR + "full.txt")
    assert full is not None
    assert full.document_type == "Complete submission text file"
    assert full.form_type == "SC 13G/A"
    assert meta.accepted_at is None


async def test_client_reads_the_index_once_and_skips_other_hosts(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("-index.htm"):
            return httpx.Response(200, text=NVDA_PAGE)
        return page(request)

    client, recorder, _ = edgar_client(tmp_path, respond)
    first = await client.filing_meta(NVDA + "nvda-20240128.htm")
    second = await client.filing_meta(NVDA + "ex99.htm")
    times = await client.filing_times(NVDA + "nvda-20240128.htm")
    assert first is not None
    assert second is not None
    assert second.document_type == "EX-99.1"
    assert times.filed == date(2025, 4, 17)
    assert len(recorder.requests) == 1
    assert await client.filing_meta("https://investor.nvidia.com/news/release.html") is None
    assert await client.filing_meta(NVDA + "not-listed.htm") is None
    assert len(recorder.requests) == 1
    await client.aclose()


async def test_unreachable_index_gives_no_metadata(tmp_path: Path) -> None:
    client, _, _ = edgar_client(tmp_path, lambda r: httpx.Response(404))
    assert await client.filing_meta(NVDA + "nvda-20240128.htm") is None
    await client.aclose()


async def test_concurrent_documents_of_one_filing_fetch_its_index_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("-index.htm"):
            return httpx.Response(200, text=NVDA_PAGE)
        return page(request)

    client, recorder, _ = edgar_client(tmp_path, respond)
    direct = client.get

    async def slow_get(url: str) -> httpx.Response:
        await asyncio.sleep(0.01)
        return await direct(url)

    monkeypatch.setattr(client, "get", slow_get)
    urls = [NVDA + "nvda-20240128.htm", NVDA + "ex99.htm"] * 4
    metas = await asyncio.gather(*(client.filing_meta(url) for url in urls))
    assert [m.document_type if m else None for m in metas] == ["10-K", "EX-99.1"] * 4
    assert len(recorder.requests) == 1
    await client.aclose()
