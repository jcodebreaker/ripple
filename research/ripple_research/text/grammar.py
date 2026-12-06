import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from ripple_contracts.evidence import normalise
from ripple_research.text.dates import MONTH, MONTHS

SUFFIX = r"(?:,? (?:inc|corp|corporation|co|ltd|limited|llc|plc|incorporated)\.?)?"
NAME = rf"@e\d+@{SUFFIX}"
NUMBER = r"@n\d+@"
YEAR = r"(?:19|20)\d\d"
DAY = rf"(?:(?:{MONTH})\.? \d{{1,2}},? )"


def _listed(item: str) -> str:
    return rf"{item}(?:, {item})*,? and {item}"


LEAD = r"(?:(?:for example|for instance|in addition|in particular|additionally|specifically), )?"
DESCRIPTOR = r"our (?:(?:single )?largest |direct )?customer"
HEAD = r"(?:(?:net )?sales to |(?:net )?revenues? from )?"
SUBJECT = rf"{HEAD}(?:{DESCRIPTOR} )?{NAME}(?:, {DESCRIPTOR},)?"
VERB = r"(?:accounted for|represented|comprised|was|were) (?:approximately )?"
BASE = r"of (?:our )?(?:total |net |consolidated )?(?:revenues?|net revenues?|net sales)"
ONE_PERIOD = (
    rf"(?:in|for) fiscal (?:year )?{YEAR}|for the (?:fiscal )?year ended {DAY}?{YEAR}|in {YEAR}"
)
PERIOD_LIST = (
    rf"(?:in|for) fiscal (?:years )?{_listed(YEAR)}"
    rf"|for the (?:fiscal )?years ended {DAY}?{_listed(YEAR)}"
)
SINGLE = re.compile(
    rf"{LEAD}(?:(?P<lead>{ONE_PERIOD}), )?(?P<subject>{SUBJECT}) {VERB}"
    rf"(?P<numbers>{NUMBER}) {BASE}(?:,? (?P<tail>{ONE_PERIOD}))?"
)
NAMES = re.compile(
    rf"{LEAD}(?:(?P<lead>{ONE_PERIOD}), )?(?P<subject>{HEAD}{_listed(NAME)}) {VERB}"
    rf"(?P<numbers>{_listed(NUMBER)}) {BASE}"
    rf"(?:(?:,? (?P<tail>{ONE_PERIOD}))?,? respectively|,? respectively,? (?P<after>{ONE_PERIOD}))"
)
YEARS = re.compile(
    rf"{LEAD}(?P<subject>{SUBJECT}) {VERB}(?P<numbers>{_listed(NUMBER)}) {BASE}"
    rf"(?:,? respectively,? (?P<after>{PERIOD_LIST})|,? (?P<tail>{PERIOD_LIST}),? respectively)"
)
TOKEN = re.compile(r"@([en])(\d+)@")
PHRASE_DAY = re.compile(rf"(?P<month>{MONTH})\.? (?P<day>\d{{1,2}})")
PLAIN_YEAR = re.compile(rf"in {YEAR}")
DAYLESS_END = re.compile(rf"for the (?P<fiscal>fiscal )?years? ended {YEAR}")
NOT_TEMPLATE = "the number's sentence does not match the accepted revenue-share template"
WRONG_PAIRING = "the respectively list ties the number to another company"
OTHER_COMPANY = "the number's sentence names a company other than the counterparty"
OWNER_LISTED = "the respectively list names the filing company itself"
REPEATED = "the respectively list names the same company or year twice"


@dataclass(frozen=True)
class Token:
    kind: str
    key: str
    span: tuple[int, int]


@dataclass(frozen=True)
class Phrase:
    year: int
    month: int | None
    day: int | None
    calendar: bool
    ending: bool = False


@dataclass(frozen=True)
class Parties:
    counterparty: str
    owner: str


@dataclass(frozen=True)
class Match:
    phrase: Phrase | None
    reason: str | None


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("@", " ? ")


def skeleton(text: str, tokens: Sequence[Token]) -> str:
    pieces: list[str] = []
    cursor = 0
    for index, token in enumerate(sorted(tokens, key=lambda t: t.span)):
        if token.span[0] < cursor:
            return ""
        pieces.append(_plain(text[cursor : token.span[0]]))
        pieces.append(f"@{token.kind}{index}@")
        cursor = token.span[1]
    pieces.append(_plain(text[cursor:]))
    return normalise("".join(pieces)).strip().rstrip(".!?").strip()


def period_phrase(text: str | None, index: int) -> Phrase | None:
    if text is None:
        return None
    years = [int(y) for y in re.findall(YEAR, text)]
    day = PHRASE_DAY.search(text)
    dayless = DAYLESS_END.match(text) if day is None else None
    return Phrase(
        years[min(index, len(years) - 1)],
        MONTHS[day["month"]] if day else None,
        int(day["day"]) if day else None,
        PLAIN_YEAR.fullmatch(text) is not None or (dayless is not None and not dayless["fiscal"]),
        dayless is not None and bool(dayless["fiscal"]),
    )


def token_keys(text: str, kind: str, ordered: Sequence[Token]) -> list[str] | None:
    found = [int(m[2]) for m in TOKEN.finditer(text) if m[1] == kind]
    if any(i >= len(ordered) or ordered[i].kind != kind for i in found):
        return None
    return [ordered[i].key for i in found]


def _listing_problem(names: Sequence[str], years: Sequence[str], owner: str) -> str | None:
    if owner in names:
        return OWNER_LISTED
    if len(set(names)) != len(names) or len(set(years)) != len(years):
        return REPEATED
    return None


def _choose(found: re.Match[str], ordered: Sequence[Token], target: int, parties: Parties) -> Match:
    groups = found.groupdict()
    periods = [groups.get(k) for k in ("lead", "tail", "after") if groups.get(k)]
    names = token_keys(found["subject"], "e", ordered)
    numbers = token_keys(found["numbers"], "n", ordered)
    if names is None or numbers is None or len(periods) > 1 or ordered[target].key not in numbers:
        return Match(None, NOT_TEMPLATE)
    position = numbers.index(ordered[target].key)
    years = re.findall(YEAR, periods[0] or "") if found.re is YEARS else []
    if (len(names) > 1 and len(names) != len(numbers)) or (years and len(years) != len(numbers)):
        return Match(None, NOT_TEMPLATE)
    problem = _listing_problem(names, years, parties.owner) if len(numbers) > 1 else None
    if problem is not None:
        return Match(None, problem)
    named = names[position] if len(names) > 1 else names[0]
    if named != parties.counterparty:
        return Match(None, WRONG_PAIRING if len(names) > 1 else OTHER_COMPANY)
    return Match(period_phrase(periods[0] if periods else None, position), None)


def match_template(text: str, tokens: Sequence[Token], target: Token, parties: Parties) -> Match:
    ordered = sorted(tokens, key=lambda t: t.span)
    form = skeleton(text, ordered)
    index = ordered.index(target)
    for pattern in (SINGLE, NAMES, YEARS):
        found = pattern.fullmatch(form)
        if found is not None:
            return _choose(found, ordered, index, parties)
    return Match(None, NOT_TEMPLATE)
