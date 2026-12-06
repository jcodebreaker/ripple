import re
from collections.abc import Sequence
from dataclasses import dataclass

from ripple_contracts.evidence import normalise
from ripple_contracts.names import AliasEntry, is_common_word, resolve_mentions
from ripple_research.text.sentences import sentence_bounds

DEFINED = re.compile(
    r"\s*,?\s*\(\s*(?:the\s+|together with its (?:consolidated )?subsidiaries,?\s+)?"
    r"[\"“](?P<alias>[A-Z][\w&.\- ]{1,38}?)[\"”]\s*\)"
    r"|,?\s+which we refer to as\s+[\"“]?(?P<referred>[A-Z][\w&.\-]{1,38})[\"”]?"
)
GENERIC = frozenset(
    {"company", "registrant", "we", "us", "our", "group", "parent", "notes", "agreement", "plan"}
)
ROLE_WORDS = frozenset(
    {
        "agent",
        "borrower",
        "buyer",
        "customer",
        "guarantor",
        "holdings",
        "issuer",
        "lender",
        "licensee",
        "licensor",
        "obligor",
        "purchaser",
        "seller",
        "subsidiary",
        "supplier",
        "trustee",
        "vendor",
    }
)
NAME_STOP = frozenset({"inc", "corp", "corporation", "co", "company", "ltd", "limited", "llc"})
MIN_ALIAS_CHARS = 2
PERCENT = re.compile(r"\d(?:\.\d+)?\s?(?:%|percent\b)")
ENDING_WORDS = re.compile(
    r"\b(?:no longer|terminated|ceased|divested|completed the sale of)\b", re.IGNORECASE
)
LEAD = r"(?:(?:in|during) (?:fiscal (?:year )?)?(?:19|20)\d\d, )?"
LEVEL = r"(?:(?:a|one of our|our) )?(?:(?:significant|major|material|largest) )?"
CUSTOMER_ENDED = re.compile(
    rf"{LEAD}(?:@x@ (?:is|was|has been) no longer {LEVEL}customers?"
    rf"|@x@ ceased to be {LEVEL}customers?"
    r"|we (?:no longer|ceased to) (?:sell|supply) (?:products )?to @x@)"
)
SUPPLIER_ENDED = re.compile(
    rf"{LEAD}(?:@x@ (?:is|was|has been) no longer {LEVEL}suppliers?"
    r"|we (?:no longer|ceased to) (?:purchase|buy|source) (?:[a-z]+ ){0,4}from @x@"
    r"|(?:our|the) (?:supply )?agreement with @x@ (?:was|has been) terminated)"
)


@dataclass(frozen=True)
class Defined:
    alias: str
    span: tuple[int, int]


@dataclass(frozen=True)
class Ending:
    entity_id: str
    relation: str
    span: tuple[int, int]
    via_subsidiary: bool


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w&]+", text.casefold()) if w not in NAME_STOP]


def _role_word(alias: str) -> bool:
    return any(w.rstrip("s") in ROLE_WORDS or w in ROLE_WORDS for w in _words(alias))


def _belongs(alias: str, name: str) -> bool:
    if set(_words(alias)) & set(_words(name)):
        return True
    acronym = "".join(w[0] for w in re.findall(r"[A-Z][\w&]*", name))
    compact = alias.replace(".", "").replace(" ", "")
    return compact.isupper() and len(compact) >= MIN_ALIAS_CHARS and acronym.startswith(compact)


def usable_alias(alias: str, name: str) -> bool:
    if len(alias) < MIN_ALIAS_CHARS or alias == name or _role_word(alias):
        return False
    if normalise(alias) in GENERIC or is_common_word(alias):
        return False
    return _belongs(alias, name)


def defined_aliases(text: str, full_names: Sequence[str]) -> list[Defined]:
    found: dict[str, Defined] = {}
    for name in sorted({n for n in full_names if len(n) > 3}, key=len, reverse=True):
        for start in (m.start() for m in re.finditer(re.escape(name), text)):
            after = DEFINED.match(text, start + len(name))
            if after is None:
                continue
            alias = (after["alias"] or after["referred"]).strip().rstrip(".")
            if not usable_alias(alias, name):
                continue
            found.setdefault(alias, Defined(alias, (start, after.end())))
    return list(found.values())


def sentence_spans(text: str, marker: re.Pattern[str]) -> list[tuple[int, int]]:
    spans = {sentence_bounds(text, m.start()) for m in marker.finditer(text)}
    return sorted(spans)


def _skeleton(sentence: str, start: int, mention_span: tuple[int, int]) -> str:
    low, high = mention_span[0] - start, mention_span[1] - start
    marked = sentence[:low] + "@x@" + sentence[high:]
    return re.sub(r"\s+", " ", marked.strip()).rstrip(".").strip()


def _lowered(skeleton: str) -> str:
    return skeleton[:1].lower() + skeleton[1:] if not skeleton.startswith("@") else skeleton


def endings(text: str, aliases: Sequence[AliasEntry], owner_id: str) -> list[Ending]:
    found: list[Ending] = []
    for start, end in sentence_spans(text, ENDING_WORDS):
        sentence = text[start:end]
        mentions = [m for m in resolve_mentions(sentence, aliases) if m.entity_id != owner_id]
        if len({m.entity_id for m in mentions}) != 1:
            continue
        mention = mentions[0]
        span = (start + mention.span[0], start + mention.span[1])
        skeleton = _lowered(_skeleton(text[start:end], start, span))
        for relation, template in (("customer", CUSTOMER_ENDED), ("supplier", SUPPLIER_ENDED)):
            if template.fullmatch(skeleton):
                found.append(
                    Ending(mention.entity_id, relation, (start, end), mention.via_subsidiary)
                )
    return found
