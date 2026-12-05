import hashlib
from datetime import date
from pathlib import Path

import pytest

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import FilingMeta
from ripple_contracts.testing import FakeFilingSource
from ripple_contracts.testing.fake_filings import FAKE_BASE_URL

REAL_URL = "https://www.sec.gov/Archives/edgar/data/1/example.htm"


@pytest.fixture
def source(tmp_path: Path) -> FakeFilingSource:
    (tmp_path / "a.txt").write_text("Annual report A\n\nNvidia is a customer of TSMC.\n", "utf-8")
    (tmp_path / "b.txt").write_text("\n Annual report B\nTSMC makes chips.\n", "utf-8")
    (tmp_path / "ignored.md").write_text("not served", "utf-8")
    return FakeFilingSource(tmp_path, urls={REAL_URL: "b.txt"})


async def test_search_matches_all_terms(source: FakeFilingSource) -> None:
    hits = await source.search("nvidia TSMC", ["10-K"], ["0001045810"], limit=5)
    assert [h.url for h in hits] == [FAKE_BASE_URL + "a.txt"]
    assert hits[0].title == "Annual report A"
    assert hits[0].form_type == "10-K"
    assert hits[0].cik == "0001045810"
    assert "Nvidia" in hits[0].snippet


async def test_search_defaults_and_limit(source: FakeFilingSource) -> None:
    hits = await source.search("tsmc", [], [], limit=1)
    assert len(hits) == 1
    assert hits[0].form_type == "10-K"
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


async def test_empty_file_gets_a_placeholder_title(tmp_path: Path) -> None:
    (tmp_path / "empty.txt").write_text("", "utf-8")
    document, _ = await FakeFilingSource(tmp_path).fetch(FAKE_BASE_URL + "empty.txt")
    assert document.title == "Untitled"


async def test_filing_meta_returns_only_what_was_given(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("Annual report", "utf-8")
    meta = FilingMeta(
        url=REAL_URL,
        form_type="10-K",
        document_type="10-K",
        registrant_cik="0001045810",
        registrant_name="NVIDIA CORP",
        filed=date(2025, 2, 26),
    )
    source = FakeFilingSource(tmp_path, urls={REAL_URL: "a.txt"}, meta={REAL_URL: meta})
    assert await source.filing_meta(REAL_URL) == meta
    assert await source.filing_meta(FAKE_BASE_URL + "a.txt") is None
