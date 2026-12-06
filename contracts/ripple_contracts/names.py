import re
from collections.abc import Iterable, Sequence
from typing import Literal

from ripple_contracts.enums import AliasKind, SlotKind
from ripple_contracts.evidence import normalise, normalise_with_map
from ripple_contracts.models import Entity, Model
from ripple_contracts.profile import ProfileFact

MIN_TICKER_CHARS = 3
MAX_UPPER_NAME_CHARS = 5
COMMON_WORD_NAMES = frozenset(
    {
        "alphabet",
        "amazon",
        "apple",
        "ase",
        "azure",
        "coherent",
        "credo",
        "delta",
        "lam",
        "meta",
        "micron",
        "oracle",
        "quanta",
        "spil",
        "tel",
    }
)
CORPORATE_SUFFIX = re.compile(
    r"^(?:inc|corp|corporation|co|company|ltd|limited|llc|plc|incorporated)\b\.?$"
)
NEXT_WORD = re.compile(r"^[\s,]*([A-Za-z][\w.&-]*)")
PREVIOUS_WORD = re.compile(r"([A-Za-z][\w&-]*)[\s\"'\u201c\u2018]+$")
SENTENCE_LEAD = re.compile(r"(?:^|[.!?:;\n\u2022]|\n\s*[-*])[\s\"'(\u201c\u2018]*$")
ARTICLES = frozenset({"a", "an"})


class AliasEntry(Model):
    text: str
    entity_id: str
    alias_kind: AliasKind
    source: Literal["seed", "profile"]


class Mention(Model):
    entity_id: str
    span: tuple[int, int]
    alias_text: str
    via_subsidiary: bool


def is_common_word(name: str) -> bool:
    return normalise(name) in COMMON_WORD_NAMES


def _exact_case(name: str) -> bool:
    upper_short = name.isupper() and len(name) <= MAX_UPPER_NAME_CHARS
    return upper_short or is_common_word(name)


def seed_aliases(entities: Iterable[Entity]) -> list[AliasEntry]:
    found: list[AliasEntry] = []
    for entity in entities:
        named = [(entity.name, AliasKind.LEGAL), (entity.short_name, AliasKind.SHORT)]
        named += [(a, AliasKind.SHORT) for a in entity.aliases]
        if entity.ticker.isalpha() and len(entity.ticker) >= MIN_TICKER_CHARS:
            named.append((entity.ticker, AliasKind.TICKER))
        found += [
            AliasEntry(text=t, entity_id=entity.entity_id, alias_kind=k, source="seed")
            for t, k in named
        ]
    return found


def profile_aliases(facts: Iterable[ProfileFact]) -> list[AliasEntry]:
    found: list[AliasEntry] = []
    for fact in facts:
        if fact.object_name is None:
            continue
        if fact.kind == SlotKind.PROFILE_ALIAS:
            kind = AliasKind(fact.key)
        elif fact.kind == SlotKind.PROFILE_STRUCTURE and fact.key == AliasKind.SUBSIDIARY:
            kind = AliasKind.SUBSIDIARY
        else:
            continue
        found.append(
            AliasEntry(
                text=fact.object_name, entity_id=fact.entity_id, alias_kind=kind, source="profile"
            )
        )
    return found


def usable(aliases: Iterable[AliasEntry]) -> list[AliasEntry]:
    owners: dict[str, set[str]] = {}
    for alias in aliases:
        owners.setdefault(normalise(alias.text), set()).add(alias.entity_id)
    unique = {a.text.strip(): a for a in aliases if len(owners[normalise(a.text)]) == 1}
    return [a for t, a in sorted(unique.items()) if t]


def _capitalised_next(text: str, end: int) -> bool:
    following = NEXT_WORD.match(text[end : end + 40])
    if following is None or text[end : end + 1] == ",":
        return False
    word = following[1]
    return word[:1].isupper() and CORPORATE_SUFFIX.match(word.lower()) is None


def _inside_other_name(text: str, span: tuple[int, int]) -> bool:
    if _capitalised_next(text, span[1]):
        return True
    previous = PREVIOUS_WORD.search(text[max(0, span[0] - 40) : span[0]])
    lead = SENTENCE_LEAD.search(text[max(0, span[0] - 12) : span[0]]) is not None
    if previous is None or lead:
        return False
    return previous[1].lower() in ARTICLES or previous[1][:1].isupper()


def _single_word_before_name(text: str, span: tuple[int, int]) -> bool:
    single = re.search(r"\s", text[span[0] : span[1]]) is None
    return single and _capitalised_next(text, span[1])


def _exact_spans(text: str, name: str) -> list[tuple[int, int]]:
    pattern = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w])(?!-\w)")
    spans = [(m.start(), m.end()) for m in pattern.finditer(text)]
    if is_common_word(name):
        return [s for s in spans if not _inside_other_name(text, s)]
    return spans


def _spans(text: str, alias: AliasEntry) -> list[tuple[int, int]]:
    name = alias.text.strip()
    if _exact_case(name):
        return _exact_spans(text, name)
    mapped = normalise_with_map(text)
    pattern = re.compile(r"(?<![\w-])" + re.escape(normalise(name)) + r"(?![\w])(?!-\w)")
    spans = [
        (mapped.origin[m.start()], mapped.origin[m.end() - 1] + 1)
        for m in pattern.finditer(mapped.text)
    ]
    capitalised = name[:1].isupper()
    return [s for s in spans if not (capitalised and text[s[0]].islower())]


def _at_sentence_start(text: str, position: int) -> bool:
    return SENTENCE_LEAD.search(text[max(0, position - 12) : position]) is not None


def _common_only(name: str) -> bool:
    upper_short = name.isupper() and len(name) <= MAX_UPPER_NAME_CHARS
    return is_common_word(name) and not upper_short


def _confirmed(text: str, found: Sequence[Mention]) -> list[Mention]:
    plain = {m.entity_id for m in found if not _common_only(m.alias_text)}
    return [
        m
        for m in found
        if m.entity_id in plain
        or not _common_only(m.alias_text)
        or not _at_sentence_start(text, m.span[0])
    ]


def _outermost(found: Sequence[Mention]) -> list[Mention]:
    ordered = sorted(found, key=lambda m: (m.span[0], -m.span[1], m.via_subsidiary, m.entity_id))
    kept: list[Mention] = []
    for mention in ordered:
        if kept and mention.span[0] < kept[-1].span[1]:
            continue
        kept.append(mention)
    return kept


def resolve_mentions(text: str, aliases: Sequence[AliasEntry]) -> list[Mention]:
    found = [
        Mention(
            entity_id=a.entity_id,
            span=span,
            alias_text=a.text,
            via_subsidiary=a.alias_kind == AliasKind.SUBSIDIARY,
        )
        for a in usable(aliases)
        for span in _spans(text, a)
    ]
    kept = _outermost(_confirmed(text, found))
    return [m for m in kept if not _single_word_before_name(text, m.span)]


def mentioned_entities(text: str, aliases: Sequence[AliasEntry]) -> list[str]:
    return sorted({m.entity_id for m in resolve_mentions(text, aliases)})
