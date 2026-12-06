import re
from dataclasses import dataclass
from datetime import date, datetime

from ripple_contracts.enums import ClaimUnit, FactBasis, SlotKind
from ripple_contracts.profile import name_key
from ripple_research.profile.facts import CODE_TEMPLATE, Read, Reading, Source, Subject, read_fact
from ripple_research.profile.facts import quoted as quoted_claim
from ripple_research.profile.structured import REGIONS
from ripple_research.text.grammar import BASE, LEAD, ONE_PERIOD, VERB, period_phrase
from ripple_research.text.numbers import ParsedNumber, has_fraction_character, parse_numbers
from ripple_research.text.sentences import (
    covers,
    narrow_bounds,
    previous_sentence,
    sentence_bounds,
)
from ripple_research.verify.tie import DISQUALIFIER, fiscal_label, tied_year

NUMBER_MARK = "@n@"
REVENUE = r"(?:(?:net )?revenues?|(?:net )?sales)"
EXCLUDED = (
    r"(?!(?:other|all|remaining|each|both|combined|total|largest|smallest|two|three|four"
    r"|reportable|operating|business|segment)\b)"
)
WORD = rf"{EXCLUDED}[a-z0-9][a-z0-9&\-]*"
NAME = rf"(?P<name>{WORD}(?: {WORD}){{0,3}})"
SEGMENT_SUBJECT = (
    rf"(?:{REVENUE} (?:from|of|in) )?(?:our |the )?{NAME} (?:reportable |operating )?segment"
)
REGION_SUBJECT = (
    rf"(?:{REVENUE} (?:from|in|to) )?(?:customers (?:in|located in|based in) )?"
    r"(?P<region>(?:the )?[a-z][a-z.\- ]{1,30}?)"
)


def _clause(subject: str) -> re.Pattern[str]:
    return re.compile(
        rf"{LEAD}(?:(?P<lead>{ONE_PERIOD}), )?(?P<subject>{subject}) {VERB}{NUMBER_MARK} {BASE}"
        rf"(?:,? (?P<tail>{ONE_PERIOD}))?"
    )


SEGMENT_TEMPLATE = _clause(SEGMENT_SUBJECT)
REGION_TEMPLATE = _clause(REGION_SUBJECT)
LOOKBACK_SCOPE = re.compile(
    r"\b(?:discontinu\w*|acqui\w*|subsidiar\w*|joint ventures?|investees?|predecessors?"
    r"|divest\w*|merg(?:e|er|ers|ed|es|ing)|former\w*|spin\w*|spun|carve\w*|held for sale"
    r"|sold|dispos\w*|deconsolidat\w*|affiliat\w*|equity[- ]method)\b"
)
LINKING_WORDS = frozenset({"and", "&", "of", "the"})
LOOKBACK_SENTENCES = 2


@dataclass(frozen=True)
class Stated:
    kind: SlotKind
    key: str
    label: str | None
    value: float
    span: tuple[int, int]


def _capitalised(words: str) -> bool:
    return all(
        w[:1].isupper() or w[:1].isdigit() or any(c.isupper() for c in w)
        for w in words.split()
        if w.lower() not in LINKING_WORDS
    )


def _lookback(text: str, start: int) -> str:
    earlier = start
    for _ in range(LOOKBACK_SENTENCES):
        earlier -= len(previous_sentence(text, earlier))
    return text[earlier:start].lower()


def _skeleton(text: str, span: tuple[int, int], number: tuple[int, int]) -> str:
    marked = text[span[0] : number[0]] + NUMBER_MARK + text[number[1] : span[1]]
    return re.sub(r"\s+", " ", marked).strip().rstrip(".!?").strip()


def _trimmed(text: str, span: tuple[int, int]) -> tuple[int, int]:
    piece = text[span[0] : span[1]]
    start = span[0] + len(piece) - len(piece.lstrip())
    return start, span[0] + len(piece.rstrip())


def _subject(raw: str, found: re.Match[str]) -> tuple[SlotKind, str, str | None] | None:
    if "name" in found.re.groupindex:
        label = raw[found.start("name") : found.end("name")]
        if not _capitalised(label) or DISQUALIFIER.search(label.lower()):
            return None
        return SlotKind.PROFILE_SEGMENT, name_key(label), label
    named = raw[found.start("region") : found.end("region")]
    stem = named[4:] if named.lower().startswith("the ") else named
    code = REGIONS.get(re.sub(r"\W", "", stem).casefold())
    if code is None or not stem[:1].isupper():
        return None
    return SlotKind.PROFILE_GEO, code, None


def _matched(raw: str) -> re.Match[str] | None:
    lowered = raw.lower()
    if len(lowered) != len(raw):
        return None
    return SEGMENT_TEMPLATE.fullmatch(lowered) or REGION_TEMPLATE.fullmatch(lowered)


def _sentence(text: str, number: ParsedNumber, year_end: date) -> Stated | None:
    narrow = narrow_bounds(text, number.start)
    if not covers(text, narrow, sentence_bounds(text, number.start)):
        return None
    span = _trimmed(text, narrow)
    sentence = text[span[0] : span[1]]
    shares = [n for n in parse_numbers(sentence) if n.unit == ClaimUnit.FRACTION]
    if len(shares) != 1 or has_fraction_character(sentence) or not 0.0 < number.value <= 1.0:
        return None
    if LOOKBACK_SCOPE.search(_lookback(text, span[0])):
        return None
    raw = _skeleton(text, span, (number.start, number.end))
    found = _matched(raw)
    subject = _subject(raw, found) if found is not None else None
    if found is None or subject is None:
        return None
    phrase = period_phrase(found["lead"] or found["tail"], 0)
    if tied_year(phrase, year_end).year != fiscal_label(year_end):
        return None
    return Stated(subject[0], subject[1], subject[2], number.value, span)


def stated_shares(text: str, year_end: date) -> list[Stated]:
    found: dict[tuple[SlotKind, str], list[Stated]] = {}
    for number in parse_numbers(text):
        if number.unit != ClaimUnit.FRACTION:
            continue
        stated = _sentence(text, number, year_end)
        if stated is not None:
            found.setdefault((stated.kind, stated.key), []).append(stated)
    return [items[0] for items in found.values() if len({round(s.value, 6) for s in items}) == 1]


def share_reads(
    source: Source, year_end: date, kinds: frozenset[SlotKind], now: datetime
) -> list[Read]:
    reads: list[Read] = []
    for stated in stated_shares(source.text, year_end):
        if stated.kind not in kinds:
            continue
        subject = Subject(stated.kind, stated.key, object_name=stated.label)
        claim = quoted_claim(source, subject, stated.span, CODE_TEMPLATE, stated.value)
        reading = Reading(stated.value, FactBasis.DISCLOSED, (claim,))
        reads.append(read_fact(source, subject, reading, now))
    return reads
