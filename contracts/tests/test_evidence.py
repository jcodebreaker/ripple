import hashlib
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import ClaimUnit, SlotKind, SourceTier, VerifierResult
from ripple_contracts.evidence import (
    COMPANY_DOMAINS,
    collapse_origins,
    confidence,
    domain_owner,
    fetch_allowed,
    find_span,
    find_spans,
    half_life_months,
    n_eff_for,
    normalise,
    normalise_with_map,
    origin_key,
    recency,
    registrable_domain,
    score_s,
    scored_evidence,
    tier_from_url,
)
from ripple_contracts.models import Claim, Document

NOW = datetime(2026, 12, 4, tzinfo=UTC)
MSFT_REFUSED = (
    "x%2Fcommunity%2Fpost x%2fcommunity x%5Ccommunity %63ommunity/post community;x=1/post "
    "community./post Community/post T5/board/x wiki/x feedback/x comments/x "
    "investor#community %252Fcommunity/x %2563ommunity/x %43OMMUNITY/x communit%79/x "
    "community\u2024/x %E2%80%8Bcommunity/x c%C2%ADommunity/x \uff43ommunity/x "
    "x%EF%BC%8Fwiki/y community-hub/x communities/x techcommunity/x x.community/y "
    "x/\u2025/y x/.%2E/community searchresults/x research/blog/x press/nvidia-blog-post "
    "forum-general/x site-search/x x/comments-section/y x/blog_post/y "
    "x/discussion-board/y aicommunity/x developer-community/x user-community/x x/reviews/y "
    "x/members/y member-area/x profiles/x ideas/x qna/x discuss/x searchlight-security"
)


def _document(url: str, tier: SourceTier, published: date | None, text: str = "t") -> Document:
    digest = hashlib.sha256(text.encode()).hexdigest()
    return Document(
        doc_id="doc_" + digest[:16],
        url=url,
        title="Doc",
        publisher="Pub",
        tier=tier,
        published_at=published,
        fetched_at=NOW,
        sha256=digest,
        storage_path="x",
    )


def _claim(claim_id: str, result: VerifierResult, kind: SlotKind = SlotKind.EDGE_EXISTS) -> Claim:
    return Claim(
        claim_id=claim_id,
        doc_id="doc_0000000000000000",
        span_start=0,
        span_end=10,
        quote="q" * 25,
        slot_kind=kind,
        subject_id="nvda",
        object_id="tsmc",
        unit=ClaimUnit.TEXT,
        extractor_model="m",
        verifier_result=result,
        created_at=NOW,
    )


def test_normalise_folds_quotes_width_case_and_space() -> None:
    assert normalise("  \u201cNVIDIA\u201d\u00a0 \uff21  sells\n\tGPUs ") == '"nvidia" a sells gpus'
    mapped = normalise_with_map("ab  c")
    assert mapped.text == "ab c"
    assert mapped.origin == (0, 1, 4, 4)


def test_find_span_maps_back_to_the_original_text() -> None:
    text = "Sales to  \u2018Microsoft\u2019 rose. Sales to 'Microsoft' rose."
    assert find_span(text, "to 'MICROSOFT' rose") == (6, 26)
    assert list(find_spans(text, "'microsoft' rose")) == [(10, 26), (37, 53)]
    assert find_span(text, "Oracle") is None
    assert find_span(text, "   ") is None


@pytest.mark.parametrize(
    ("url", "domain"),
    [
        ("https://www.sec.gov/Archives/x.htm", "sec.gov"),
        ("https://news.example.co.uk/a", "example.co.uk"),
        ("https://www.ibiden.co.jp/ir/", "ibiden.co.jp"),
        ("https://investor.atmeta.com/x", "atmeta.com"),
        ("https://co.uk/", "co.uk"),
        ("not a url", ""),
    ],
)
def test_registrable_domain(url: str, domain: str) -> None:
    assert registrable_domain(url) == domain


def test_tiers_and_owners_follow_the_domain_lists() -> None:
    assert tier_from_url("https://efts.sec.gov/LATEST/search") == SourceTier.FILING
    assert tier_from_url("https://investor.nvidia.com/news/x") == SourceTier.COMPANY_IR
    assert tier_from_url("https://blogs.nvidia.com/x") == SourceTier.NEWS
    assert tier_from_url("https://www.reuters.com/x") == SourceTier.NEWS
    assert domain_owner("https://ir.aboutamazon.com/x") == "amzn"
    assert domain_owner("https://www.reuters.com/x") is None
    assert len(COMPANY_DOMAINS) == 42


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://www.sec.gov/Archives/edgar/data/1/x.htm", True),
        ("https://investor.nvidia.com/news", True),
        ("http://www.sec.gov/Archives/x.htm", False),
        ("https://www.sec.gov.evil.com/x", False),
        ("https://user:pw@www.sec.gov/x", False),
        ("https://www.sec.gov:8443/x", False),
        ("https://www.reuters.com/x", False),
        ("file:///etc/passwd", False),
        ("https://evil.com\\.sec.gov/x", False),
        ("https://www.sec.gov%2eevil.com/", False),
        ("https://www.sec.gov\t.evil.com/", False),
        ("https:///www.sec.gov/x", False),
        ("https://s\u0435c.gov/x", False),
    ],
)
def test_fetch_allow_list(url: str, allowed: bool) -> None:
    assert fetch_allowed(url) is allowed


@pytest.mark.parametrize(
    "url",
    [
        "https://www.nvidia.com/x",
        "https://www.microsoft.com/en-us/investor",
        "https://news.samsung.com/global/x",
        "https://www.dell.com/support/kbdoc/x",
        "https://abc.xyz/investor/",
        "https://www.apple.com/newsroom/2025/01/x/",
        "https://www.tel.com/x",
        "https://www.intc.com/news-events/press-releases",
        "https://www.amd.com/en/newsroom.html",
        "https://investor.nvidia.com/news",
        "https://investors.broadcom.com/x",
        "https://ir.aboutamazon.com/news-release/x",
        "https://newsroom.intel.com/x",
        "https://news.microsoft.com/x",
        "https://nvidianews.nvidia.com/news/x",
        "https://pr.tsmc.com/english/news/x",
        "https://press.aboutamazon.com/news-releases/x",
    ],
)
def test_company_investor_and_main_hosts_are_company_ir(url: str) -> None:
    assert fetch_allowed(url)
    assert tier_from_url(url) == SourceTier.COMPANY_IR


@pytest.mark.parametrize(
    "url",
    [
        "https://sites.google.com/view/anything",
        "https://docs.google.com/document/d/x",
        "https://techcommunity.microsoft.com/t5/x",
        "https://answers.microsoft.com/x",
        "https://discussions.apple.com/x",
        "https://forums.developer.nvidia.com/x",
        "https://community.intel.com/x",
        "https://blogs.oracle.com/x",
        "https://developer.nvidia.com/x",
        "https://www.dell.com/community/x",
        "https://www.dell.com/en-us/community/x",
        "https://www.amazon.com/review/x",
        "https://www.amazon.com/Some-Item/product-reviews/B000",
        "https://www.amazon.com/gp/customer-reviews/x",
        "https://www.apple.com/forums/x",
        "https://nvidianews.nvidia.com/community/x",
        "https://pr.tsmc.com.evil.com/x",
        "https://xpr.tsmc.com/x",
        "https://nvidia.com/x",
        "https://news.google.com/articles/CBMi",
        "https://news.google.com/search?q=Nvidia%20Microsoft%20supplier",
        "https://www.google.com/search?q=Nvidia+is+Microsoft%27s+largest+supplier",
        "https://www.google.com/amp/s/evil.example/article",
        "https://www.google.com/url?q=https://evil.example",
        "https://news.nvidia.com/x",
        "https://www.amazon.com/s?k=nvidia+supplies+amazon",
        "https://www.amazon.com/Some-Seller-Product/dp/B0ABCDEFG",
        "https://www.amazon.com/sp?seller=A1B2C3",
        "https://www.amazon.com/stores/page/ABC",
        "https://www.amazon.com/gp/profile/amzn1.account.X",
        "https://www.apple.com/us/search/nvidia-supplier",
        "https://www.oracle.com/search/results?q=nvidia",
        "https://www.oracle.com/sitesearch/results",
        "https://www.intel.com/content/www/us/en/support/topics/x?q=planted",
        "https://www.dell.com/en-us/shop/x/apd/123?view=reviews",
        "https://www.nvidia.com/en-us/geforce/Forums/x",
        "https://investor.nvidia.com/../community/x",
        "https://investor.nvidia.com/./x",
        "https://www.amd.com/en/developer/discussions.html",
        "https://www.amd.com/en/developer/Discussions.HTML",
        "https://www.intc.com/stock-info/forum/x",
        "https://www.sec.gov/comments/s7-10-22/x.htm",
        "https://www.sec.gov/Comments/s7-10-22/x.htm",
        "https://www.sec.gov.evil.com/x",
        "https://evilsec.gov/x",
        *("https://www.microsoft.com/en-us/" + path for path in MSFT_REFUSED.split()),
    ],
)
def test_user_content_hosts_and_paths_are_refused(url: str) -> None:
    assert not fetch_allowed(url)
    assert tier_from_url(url) == SourceTier.NEWS


@pytest.mark.parametrize(
    "url",
    [
        "https://www.microsoft.com:443/en-us/x",
        "https://WWW.MICROSOFT.COM/en-us/x",
        "https://www.microsoft.com/en-us/x//",
        "https://www.intc.com/news-events/press-releases/detail/1/x",
        "https://about.fb.com/ltam/news/x",
        "https://www.nvidia.com/en-us/on-demand/session/x",
        "https://nvidianews.nvidia.com/news/nvidia-research-unveils-new-ai-models",
        "https://news.microsoft.com/2025/01/03/microsoft-community-investments-data-centers/",
        "https://news.samsung.com/global/samsung-electronics-announces-research-collaboration",
        "https://www.amd.com/en/newsroom/press-releases/2025-1-6-amd-and-the-ai-community.html",
        "https://investor.nvidia.com/financial-info/quarterly-results/cfo-commentary/default.aspx",
        "https://news.skhynix.com/sk-hynix-hbm-blogger-day/",
        "https://www.intc.com/news-events/press-releases/detail/1700/intel-and-research-partners",
        "https://newsroom.lamresearch.com/2025-01-29-Lam-Research-Corporation-Reports-Results",
        "https://www.microsoft.com/en-us/research/x",
    ],
)
def test_plain_company_pages_stay_allowed(url: str) -> None:
    assert fetch_allowed(url)
    assert tier_from_url(url) == SourceTier.COMPANY_IR


def test_sec_filings_stay_filing_tier() -> None:
    url = "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm"
    assert fetch_allowed(url)
    assert tier_from_url(url) == SourceTier.FILING


def test_origin_key_groups_news_by_domain_and_date() -> None:
    filing = _document("https://www.sec.gov/a", SourceTier.FILING, date(2026, 1, 1))
    news = _document("https://a.example.com/x", SourceTier.NEWS, date(2026, 1, 1))
    undated = _document("https://b.example.com/y", SourceTier.NEWS, None)
    assert origin_key(filing) == filing.sha256
    assert origin_key(news) == "example.com:2026-01-01"
    assert origin_key(undated) == "example.com:undated"


def test_recency_halves_each_half_life_and_undated_is_half() -> None:
    assert recency(None, NOW.date()) == 0.5
    assert recency(date(2025, 12, 4), date(2026, 12, 4)) == pytest.approx(0.5, abs=1e-3)
    assert recency(date(2027, 1, 1), date(2026, 12, 4)) == 1.0
    assert half_life_months(SlotKind.PRICED_IN) == 1.0
    assert half_life_months(SlotKind.EDGE_EXPOSURE) == 12.0


def test_scored_evidence_uses_tier_recency_and_match() -> None:
    document = _document("https://www.sec.gov/a", SourceTier.FILING, NOW.date())
    evidence = scored_evidence(_claim("clm_a", VerifierResult.PARTIAL), document)
    assert evidence.score == pytest.approx(0.95 * 0.6)
    assert evidence.recency == 1.0
    assert evidence.origin_key == document.sha256
    assert score_s(0.9, 0.5, 1.0) == pytest.approx(0.45)


def test_confidence_counts_each_origin_once() -> None:
    first = _document("https://www.sec.gov/a", SourceTier.FILING, NOW.date(), "one")
    second = _document("https://www.sec.gov/b", SourceTier.FILING, NOW.date(), "two")
    a = scored_evidence(_claim("clm_a", VerifierResult.EXACT), first)
    b = scored_evidence(_claim("clm_b", VerifierResult.PARTIAL), first)
    c = scored_evidence(_claim("clm_c", VerifierResult.PARTIAL), second)
    assert collapse_origins([b, a]) == [a]
    assert confidence([a, b]) == pytest.approx(0.95)
    assert confidence([a, b, a]) == confidence([a])
    assert confidence([a, c]) == pytest.approx(1 - 0.05 * (1 - 0.57))
    assert confidence([]) == 0.0
    assert n_eff_for(0.5) == pytest.approx(32.0)
