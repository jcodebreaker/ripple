import re
from collections.abc import Iterable

from ripple_contracts.evidence import normalise, normalise_with_map
from ripple_contracts.models import Document, Entity
from ripple_contracts.names import COMMON_WORD_NAMES, resolve_mentions, seed_aliases

MIN_TICKER_CHARS = 3
MAX_UPPER_NAME_CHARS = 5
EDGAR_CIK = re.compile(r"/edgar/data/0*(\d+)/")


def entity_names(entity: Entity) -> list[str]:
    names = [entity.name, entity.short_name, *entity.aliases]
    ticker = entity.ticker
    if ticker.isalpha() and len(ticker) >= MIN_TICKER_CHARS:
        names.append(ticker)
    unique = {n.strip() for n in names if n.strip()}
    return sorted(unique, key=lambda n: (-len(n), n))


def is_upper_name(name: str) -> bool:
    return name.isupper() and len(name) <= MAX_UPPER_NAME_CHARS


def is_common_word(name: str) -> bool:
    return normalise(name) in COMMON_WORD_NAMES


def _loose(name: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])" + re.escape(normalise(name)) + r"(?![\w])(?!-\w)")


CORPORATE_SUFFIX = re.compile(
    r"^(?:inc|corp|corporation|co|company|ltd|limited|llc|plc|incorporated)\b\.?$"
)
NEXT_WORD = re.compile(r"^[\s,]*([A-Za-z][\w.&-]*)")


def _loose_spans(text: str, names: Iterable[str]) -> set[tuple[int, int]]:
    mapped = normalise_with_map(text)
    return {
        (mapped.origin[m.start()], mapped.origin[m.end() - 1] + 1)
        for n in names
        for m in _loose(n).finditer(mapped.text)
        if not (n[:1].isupper() and text[mapped.origin[m.start()]].islower())
    }


def _single_word_before_name(text: str, span: tuple[int, int]) -> bool:
    single = re.search(r"\s", text[span[0] : span[1]]) is None
    return single and _capitalised_next(text, span[1])


def _capitalised_next(text: str, end: int) -> bool:
    following = NEXT_WORD.match(text[end : end + 40])
    if following is None or text[end : end + 1] == ",":
        return False
    word = following[1]
    return word[:1].isupper() and CORPORATE_SUFFIX.match(word.lower()) is None


def mention_spans(text: str, entity: Entity) -> list[tuple[int, int]]:
    return [m.span for m in resolve_mentions(text, seed_aliases([entity]))]


def mention_positions(text: str, entity: Entity) -> list[int]:
    return [start for start, _ in mention_spans(text, entity)]


def is_mentioned(text: str, entity: Entity) -> bool:
    return bool(mention_positions(text, entity))


def _names_in(text: str, entity: Entity) -> list[int]:
    folded = normalise(text)
    return [m.start() for n in entity_names(entity) for m in _loose(n).finditer(folded)]


def first_mention(text: str, entities: Iterable[Entity]) -> Entity | None:
    ranked = [
        (min(positions), -len(entity_names(e)[0]), e.entity_id, e)
        for e in entities
        if (positions := _names_in(text, e))
    ]
    return min(ranked, key=lambda r: r[:3])[3] if ranked else None


def name_key(name: str) -> str:
    words = re.findall(r"[\w&]+", normalise(name))
    while len(words) > 1 and CORPORATE_SUFFIX.match(words[-1]):
        words.pop()
    return " ".join(words)


def resolve_name(name: str, entities: Iterable[Entity]) -> list[Entity]:
    pool = list(entities)
    key = name_key(name)
    exact = [e for e in pool if any(name_key(n) == key for n in entity_names(e))]
    if exact:
        return exact
    return [
        e
        for e in pool
        if any(
            not _single_word_before_name(name, span) for span in _loose_spans(name, _plain_names(e))
        )
    ]


def _plain_names(entity: Entity) -> list[str]:
    return [n for n in entity_names(entity) if not is_upper_name(n) and not is_common_word(n)]


def _cik_value(cik: str | None) -> int | None:
    if cik is None or not cik.strip().isdigit():
        return None
    return int(cik)


def document_filers(document: Document, entities: Iterable[Entity]) -> set[str]:
    match = EDGAR_CIK.search(document.url)
    url_cik = int(match[1]) if match else None
    filers = set()
    for entity in entities:
        same_cik = url_cik is not None and _cik_value(entity.cik) == url_cik
        if same_cik or is_mentioned(document.title, entity):
            filers.add(entity.entity_id)
    return filers


def context_window(text: str, span: tuple[int, int], limit: int) -> tuple[int, int]:
    start, end = span
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    stops = [m.end() for m in re.finditer(r"[.!?](?=\s)", text[:start])]
    sentence_start = stops[-1] if stops else 0
    after = re.search(r"[.!?](?=\s|$)", text[end:])
    sentence_end = end + after.end() if after else len(text)
    low = min(line_start, sentence_start)
    high = max(line_end, sentence_end)
    return max(low, start - limit), min(high, end + limit)
