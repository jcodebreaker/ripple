import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from ripple_contracts.enums import SlotKind, SourceTier, VerifierResult
from ripple_contracts.models import Claim, Document, Evidence

STRAIGHT_QUOTES = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2033": '"',
    }
)
TIER_WEIGHTS: dict[SourceTier, float] = {
    SourceTier.FILING: 0.95,
    SourceTier.COMPANY_IR: 0.90,
    SourceTier.VENDOR: 0.70,
    SourceTier.NEWS: 0.60,
    SourceTier.INFERENCE: 0.30,
    SourceTier.HUMAN: 0.98,
}
MATCH_WEIGHTS: dict[VerifierResult, float] = {
    VerifierResult.EXACT: 1.0,
    VerifierResult.PARTIAL: 0.6,
    VerifierResult.FAILED: 0.0,
}
DEFAULT_HALF_LIFE_MONTHS = 12.0
PRICED_IN_HALF_LIFE_MONTHS = 1.0
DAYS_PER_MONTH = 365.25 / 12.0
UNDATED_RECENCY = 0.5
N_EFF_BASE = 2.0
N_EFF_SCALE = 60.0
MULTI_PART_SUFFIXES = frozenset(
    {
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.jp",
        "ne.jp",
        "or.jp",
        "com.tw",
        "org.tw",
        "co.kr",
        "or.kr",
        "com.cn",
        "com.hk",
        "com.sg",
        "co.in",
        "co.nz",
        "com.br",
        "com.mx",
    }
)
FILING_DOMAINS = frozenset({"sec.gov"})
COMPANY_DOMAINS: dict[str, tuple[str, ...]] = {
    "nvda": ("nvidia.com",),
    "amd": ("amd.com",),
    "avgo": ("broadcom.com",),
    "mrvl": ("marvell.com",),
    "intc": ("intel.com",),
    "qcom": ("qualcomm.com",),
    "msft": ("microsoft.com",),
    "googl": ("abc.xyz", "google.com"),
    "amzn": ("amazon.com", "aboutamazon.com"),
    "meta": ("meta.com", "atmeta.com"),
    "orcl": ("oracle.com",),
    "aapl": ("apple.com",),
    "tsmc": ("tsmc.com",),
    "samsung": ("samsung.com",),
    "skhynix": ("skhynix.com",),
    "mu": ("micron.com",),
    "asml": ("asml.com",),
    "amat": ("appliedmaterials.com",),
    "lrcx": ("lamresearch.com",),
    "klac": ("kla.com",),
    "tel": ("tel.com",),
    "advantest": ("advantest.com",),
    "ase": ("aseglobal.com",),
    "amkr": ("amkor.com",),
    "smci": ("supermicro.com",),
    "dell": ("dell.com", "delltechnologies.com"),
    "hpe": ("hpe.com",),
    "honhai": ("foxconn.com", "honhai.com"),
    "quanta": ("quantatw.com",),
    "wistron": ("wistron.com",),
    "wiwynn": ("wiwynn.com",),
    "anet": ("arista.com",),
    "cls": ("celestica.com",),
    "cohr": ("coherent.com",),
    "lite": ("lumentum.com",),
    "crdo": ("credosemi.com",),
    "vrt": ("vertiv.com",),
    "delta": ("deltaww.com",),
    "mpwr": ("monolithicpower.com",),
    "ibiden": ("ibiden.com", "ibiden.co.jp"),
    "swks": ("skyworksinc.com",),
    "crus": ("cirrus.com",),
}
DOMAIN_OWNERS: dict[str, str] = {d: e for e, domains in COMPANY_DOMAINS.items() for d in domains}
COMPANY_HOST_PREFIXES = frozenset({"", "www", "investor", "investors", "ir", "newsroom", "news"})
COMPANY_NEWSROOM_HOSTS = frozenset(
    {"nvidianews.nvidia.com", "pr.tsmc.com", "press.aboutamazon.com"}
)
FORUM_SEGMENTS = ("answers", "ask", "community", "discussions", "forum", "forums", "groups", "t5")
POST_SEGMENTS = ("blog", "blogs", "customer-reviews", "product-reviews", "profile", "questions")
REVIEW_SEGMENTS = ("review", "reviews", "thread", "threads", "users")
USER_CONTENT_SEGMENTS = frozenset({*FORUM_SEGMENTS, *POST_SEGMENTS, *REVIEW_SEGMENTS})
HOST_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")


@dataclass(frozen=True)
class NormalisedText:
    text: str
    origin: tuple[int, ...]


def _fold(char: str) -> str:
    return unicodedata.normalize("NFKC", char).translate(STRAIGHT_QUOTES).casefold()


def normalise_with_map(text: str) -> NormalisedText:
    chars: list[str] = []
    origin: list[int] = []
    pending_space = False
    for index, char in enumerate(text):
        for folded in _fold(char):
            if folded.isspace():
                pending_space = bool(chars)
                continue
            if pending_space:
                chars.append(" ")
                origin.append(index)
                pending_space = False
            chars.append(folded)
            origin.append(index)
    return NormalisedText("".join(chars), tuple(origin))


def normalise(text: str) -> str:
    return normalise_with_map(text).text


def find_spans(document: str, quote: str) -> Iterator[tuple[int, int]]:
    needle = normalise(quote)
    if not needle:
        return
    mapped = normalise_with_map(document)
    position = mapped.text.find(needle)
    while position >= 0:
        end = position + len(needle) - 1
        yield mapped.origin[position], mapped.origin[end] + 1
        position = mapped.text.find(needle, position + 1)


def find_span(document: str, quote: str) -> tuple[int, int] | None:
    return next(find_spans(document, quote), None)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def registrable_domain(url: str) -> str:
    labels = [label for label in host_of(url).split(".") if label]
    if len(labels) >= 3 and ".".join(labels[-2:]) in MULTI_PART_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def domain_owner(url: str) -> str | None:
    return DOMAIN_OWNERS.get(registrable_domain(url))


def user_content_path(url: str) -> bool:
    segments = urlsplit(url).path.lower().split("/")
    return any(segment in USER_CONTENT_SEGMENTS for segment in segments)


def company_host(url: str) -> bool:
    domain = registrable_domain(url)
    if domain not in DOMAIN_OWNERS:
        return False
    host = host_of(url)
    prefix = host[: -len(domain)].rstrip(".")
    listed = prefix in COMPANY_HOST_PREFIXES or host in COMPANY_NEWSROOM_HOSTS
    return listed and not user_content_path(url)


def tier_from_url(url: str) -> SourceTier:
    if registrable_domain(url) in FILING_DOMAINS:
        return SourceTier.FILING
    if company_host(url):
        return SourceTier.COMPANY_IR
    return SourceTier.NEWS


def _clean(url: str) -> bool:
    if any(char.isspace() or char == "\\" or not char.isprintable() for char in url):
        return False
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    return parts.port in (None, 443) and HOST_PATTERN.fullmatch(host) is not None


def fetch_allowed(url: str) -> bool:
    if not _clean(url):
        return False
    return registrable_domain(url) in FILING_DOMAINS or company_host(url)


def origin_key(document: Document) -> str:
    if document.tier == SourceTier.NEWS:
        published = document.published_at.isoformat() if document.published_at else "undated"
        return f"{registrable_domain(document.url)}:{published}"
    return document.sha256


def half_life_months(kind: SlotKind) -> float:
    if kind == SlotKind.PRICED_IN:
        return PRICED_IN_HALF_LIFE_MONTHS
    return DEFAULT_HALF_LIFE_MONTHS


def recency(
    published_at: date | None, as_of: date, half_life: float = DEFAULT_HALF_LIFE_MONTHS
) -> float:
    if published_at is None:
        return UNDATED_RECENCY
    age_months = max(0, (as_of - published_at).days) / DAYS_PER_MONTH
    return float(0.5 ** (age_months / half_life))


def score_s(tier_weight: float, fresh: float, match: float) -> float:
    return tier_weight * fresh * match


def scored_evidence(claim: Claim, document: Document) -> Evidence:
    tier_weight = TIER_WEIGHTS[document.tier]
    half_life = half_life_months(claim.slot_kind)
    fresh = recency(document.published_at, claim.created_at.date(), half_life)
    match = MATCH_WEIGHTS[claim.verifier_result]
    return Evidence(
        evidence_id=claim.claim_id,
        claim=claim,
        document=document,
        tier_weight=tier_weight,
        recency=fresh,
        match=match,
        origin_key=origin_key(document),
        score=score_s(tier_weight, fresh, match),
    )


def collapse_origins(items: Iterable[Evidence]) -> list[Evidence]:
    best: dict[str, Evidence] = {}
    for item in items:
        current = best.get(item.origin_key)
        if current is None or (item.score, item.evidence_id) > (current.score, current.evidence_id):
            best[item.origin_key] = item
    return [best[key] for key in sorted(best)]


def confidence(items: Iterable[Evidence]) -> float:
    remaining = math.prod(1.0 - e.score for e in collapse_origins(items))
    return min(1.0, max(0.0, 1.0 - remaining))


def n_eff_for(value: float) -> float:
    return N_EFF_BASE + N_EFF_SCALE * value
