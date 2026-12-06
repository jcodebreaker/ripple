import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import FilingMeta
from ripple_testing import FakeFilingSource
from ripple_testing.fake_filings import FAKE_BASE_URL

REAL_URL = "https://www.sec.gov/Archives/edgar/data/1/example.htm"


@pytest.fixture
def source(tmp_path: Path) -> FakeFilingSource:
    (tmp_path / "a.txt").write_text("Annual report A\n\nNvidia is a customer of TSMC.\n", "utf-8")
    (tmp_path / "b.txt").write_text("\n Annual report B\nTSMC makes chips.\n", "utf-8")
    (tmp_path / "ignored.md").write_text("not served", "utf-8")
    return FakeFilingSource(tmp_path, urls={REAL_URL: "b.txt"})


async def test_search_matches_all_terms_with_defaults_and_limit(
    source: FakeFilingSource,
) -> None:
    hits = await source.search("nvidia TSMC", ["10-K"], ["0001045810"], limit=5)
    assert [h.url for h in hits] == [FAKE_BASE_URL + "a.txt"]
    assert hits[0].title == "Annual report A"
    assert hits[0].cik == "0001045810"
    assert "Nvidia" in hits[0].snippet
    limited = await source.search("tsmc", [], [], limit=1)
    assert len(limited) == 1
    assert limited[0].form_type == "10-K"
    assert await source.search("   ", [], [], limit=5) == []


async def test_fetch_returns_hashed_document(source: FakeFilingSource) -> None:
    document, text = await source.fetch(REAL_URL)
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert document.sha256 == digest
    assert document.doc_id == "doc_" + digest[:16]
    assert document.url == REAL_URL
    assert document.title == "Annual report B"
    with pytest.raises(NotFoundError):
        await source.fetch(FAKE_BASE_URL + "ignored.md")


async def test_filings_between_uses_acceptance_time_cik_and_form(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("Current report A\n", "utf-8")
    (tmp_path / "b.txt").write_text("Current report B\n", "utf-8")
    (tmp_path / "c.txt").write_text("Current report C\n", "utf-8")
    start = datetime(2026, 12, 7, 21, 0, tzinfo=UTC)
    end = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)

    def meta(name: str, accepted: datetime, cik: str = "1", form: str = "8-K") -> FilingMeta:
        return FilingMeta(
            url=FAKE_BASE_URL + name,
            form_type=form,
            document_type=form,
            registrant_cik=cik,
            registrant_name=name,
            filed=accepted.date(),
            accepted_at=accepted,
        )

    metas = [meta("a.txt", end), meta("b.txt", start), meta("c.txt", end, cik="2")]
    source = FakeFilingSource(tmp_path, meta={m.url: m for m in metas})
    hits = await source.filings_between(["1"], start, end, ["8-K"])
    assert [(h.url, h.accepted_at) for h in hits] == [(FAKE_BASE_URL + "a.txt", end)]
    assert await source.filings_between(["1"], start, end, ["10-K"]) == []
