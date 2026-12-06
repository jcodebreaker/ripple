import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from urllib.parse import unquote, urlsplit

from ripple_contracts.enums import SlotKind, SourceTier, VerifierResult
from ripple_contracts.models import Claim, Document, Evidence

STRAIGHT_QUOTES = str.maketrans(
    "\u2018\u2019\u201a\u201b\u2032\u201c\u201d\u201e\u201f\u2033", "'''''\"\"\"\"\""
)
TIER_WEIGHTS: dict[SourceTier, float] = {
    SourceTier.FILING: 0.95,
    SourceTier.COMPANY_IR: 0.90,
    SourceTier.VENDOR: 0.70,
    SourceTier.NEWS: 0.60,
    SourceTier.INFERENCE: 0.30,
    SourceTier.HUMAN: 0.98,
    SourceTier.OFFICIAL: 0.90,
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
        *("co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "org.au", "co.jp", "ne.jp"),
        *("or.jp", "com.tw", "org.tw", "co.kr", "or.kr", "com.cn", "com.hk", "com.sg", "co.in"),
        *("co.nz", "com.br", "com.mx"),
    }
)
FILING_DOMAINS = frozenset({"sec.gov"})
COMPANY_HOSTS: dict[str, tuple[str, ...]] = {
    "nvda": ("www.nvidia.com", "investor.nvidia.com", "nvidianews.nvidia.com"),
    "amd": ("www.amd.com", "ir.amd.com"),
    "avgo": ("www.broadcom.com", "investors.broadcom.com"),
    "mrvl": ("www.marvell.com", "investor.marvell.com"),
    "intc": ("www.intel.com", "newsroom.intel.com", "www.intc.com"),
    "qcom": ("www.qualcomm.com", "investor.qualcomm.com"),
    "msft": ("www.microsoft.com", "news.microsoft.com"),
    "googl": ("abc.xyz",),
    "amzn": ("ir.aboutamazon.com", "press.aboutamazon.com"),
    "meta": ("investor.atmeta.com", "about.fb.com"),
    "orcl": ("www.oracle.com", "investor.oracle.com"),
    "aapl": ("www.apple.com", "investor.apple.com"),
    "tsmc": ("www.tsmc.com", "investor.tsmc.com", "pr.tsmc.com"),
    "samsung": ("www.samsung.com", "news.samsung.com", "semiconductor.samsung.com"),
    "skhynix": ("www.skhynix.com", "news.skhynix.com"),
    "mu": ("www.micron.com", "investors.micron.com"),
    "asml": ("www.asml.com",),
    "amat": ("www.appliedmaterials.com", "ir.appliedmaterials.com"),
    "lrcx": ("www.lamresearch.com", "investor.lamresearch.com", "newsroom.lamresearch.com"),
    "klac": ("www.kla.com", "ir.kla.com"),
    "tel": ("www.tel.com",),
    "advantest": ("www.advantest.com",),
    "ase": ("www.aseglobal.com", "ir.aseglobal.com"),
    "amkr": ("www.amkor.com", "ir.amkor.com"),
    "smci": ("www.supermicro.com", "ir.supermicro.com"),
    "dell": ("www.dell.com", "www.delltechnologies.com", "investors.delltechnologies.com"),
    "hpe": ("www.hpe.com", "investors.hpe.com"),
    "honhai": ("www.foxconn.com", "www.honhai.com"),
    "quanta": ("www.quantatw.com",),
    "wistron": ("www.wistron.com",),
    "wiwynn": ("www.wiwynn.com",),
    "anet": ("www.arista.com", "investors.arista.com"),
    "cls": ("www.celestica.com", "corporate.celestica.com"),
    "cohr": ("www.coherent.com",),
    "lite": ("www.lumentum.com", "investor.lumentum.com"),
    "crdo": ("www.credosemi.com", "investors.credosemi.com"),
    "vrt": ("www.vertiv.com", "investors.vertiv.com"),
    "delta": ("www.deltaww.com",),
    "mpwr": ("www.monolithicpower.com", "ir.monolithicpower.com"),
    "ibiden": ("www.ibiden.com", "www.ibiden.co.jp"),
    "swks": ("www.skyworksinc.com", "investors.skyworksinc.com"),
    "crus": ("www.cirrus.com", "investor.cirrus.com"),
}
HOST_OWNERS: dict[str, str] = {h: e for e, hosts in COMPANY_HOSTS.items() for h in hosts}
FORUM_SEGMENTS = ("answers", "ask", "community", "feedback", "groups", "questions", "t5", "wiki")
USER_CONTENT_SEGMENTS = frozenset({*FORUM_SEGMENTS, "thread", "threads", "users"})
USER_CONTENT_LEAD = re.compile(
    r"\w*(?:communit\w*|forums?|discussions?|(?<!re)search\w*)|blogs?|comments?"
)
USER_CONTENT_WORDS = ("forum", "discussion", "blog", "comment", "member", "review", "profile")
USER_PLURALS = (*USER_CONTENT_WORDS, *(w + "s" for w in USER_CONTENT_WORDS))
USER_CONTENT_TOKENS = frozenset({"search", "ideas", "qna", "discuss", *USER_PLURALS})
SHORT_SLUG_WORDS = 3
SEC_USER_CONTENT = frozenset({"comments"})
ENCODED_SEPARATOR = re.compile(r"%(?:2f|5c|00|25)", re.IGNORECASE)
INVISIBLE = re.compile("[\u00ad\u034f\u180e\u200b-\u200f\u2060-\u2064\ufeff]")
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


COMPANY_DOMAINS: dict[str, tuple[str, ...]] = {
    e: tuple(sorted({registrable_domain("https://" + h) for h in hosts}))
    for e, hosts in COMPANY_HOSTS.items()
}
DOMAIN_OWNERS: dict[str, str] = {d: e for e, domains in COMPANY_DOMAINS.items() for d in domains}


def domain_owner(url: str) -> str | None:
    return DOMAIN_OWNERS.get(registrable_domain(url))


def path_names(url: str) -> list[str]:
    path = unicodedata.normalize("NFKC", unquote(urlsplit(url).path))
    return re.split(r"[/\\]", INVISIBLE.sub("", path).casefold())


def _user_part(part: str) -> bool:
    tokens = [token for token in re.split(r"[\W_]+", part) if token] or [""]
    if part in USER_CONTENT_SEGMENTS or USER_CONTENT_LEAD.fullmatch(tokens[0]):
        return True
    if len(tokens) <= SHORT_SLUG_WORDS and any(t.startswith("communit") for t in tokens):
        return True
    return any(token in USER_CONTENT_TOKENS for token in tokens)


def _user_named(name: str) -> bool:
    return any(_user_part(part) for part in name.split("."))


def user_content_path(url: str) -> bool:
    parts = urlsplit(url)
    if parts.query or parts.fragment or "?" in url or "#" in url or ";" in parts.path:
        return True
    if ENCODED_SEPARATOR.search(parts.path):
        return True
    names = path_names(url)
    if any(name and not name.strip(".") for name in names):
        return True
    return any(_user_named(name) for name in names)


def company_host(url: str) -> bool:
    return host_of(url) in HOST_OWNERS and not user_content_path(url)


def filing_host(url: str) -> bool:
    if registrable_domain(url) not in FILING_DOMAINS:
        return False
    return not any(name in SEC_USER_CONTENT for name in path_names(url))


def tier_from_url(url: str) -> SourceTier:
    if filing_host(url):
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
    return filing_host(url) or company_host(url)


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
