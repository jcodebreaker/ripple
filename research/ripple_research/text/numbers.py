import re
import unicodedata
from dataclasses import dataclass

from ripple_contracts.enums import ClaimUnit
from ripple_contracts.evidence import normalise_with_map

TOLERANCE = 0.0005
GLUE = r"\w.,/\u2044"
NUMBER = re.compile(
    rf"(?<![{GLUE}])(?P<sign>[-\u2212]\s?)?(?P<cur>\$\s?)?(?P<num>\d(?:[\d.,]*\d)?)"
    "(?![\\w/\u2044])(?![.,]\\d)"
    r"(?P<pct>\s?(?:%|percent\b|per cent\b))?"
    r"(?:\s(?P<scale>thousand|million|billion|trillion)\b)?"
)
WELL_FORMED = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
SHORT_FISCAL_YEAR = re.compile(
    r"(?:\bfy\s?'?|\bfiscal\s+(?:year\s+)?'?|(?<![\w'])')(\d{2})(?![\w%])(?![.,]\d)(?!\s%)"
)
SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
NUMBER_EDGE = frozenset("0123456789.,/\u2044")
SIGNS = frozenset("-\u2212")


@dataclass(frozen=True)
class ParsedNumber:
    value: float
    unit: ClaimUnit
    start: int
    end: int


@dataclass(frozen=True)
class YearMention:
    year: int
    start: int
    end: int


def _is_year(match: re.Match[str]) -> bool:
    plain = not (match["sign"] or match["cur"] or match["pct"] or match["scale"])
    return plain and YEAR.fullmatch(match["num"]) is not None


def _parsed(match: re.Match[str], origin: tuple[int, ...]) -> ParsedNumber | None:
    digits = match["num"]
    if WELL_FORMED.fullmatch(digits) is None or _is_year(match):
        return None
    value = float(digits.replace(",", ""))
    if match["sign"]:
        value = -value
    unit = ClaimUnit.COUNT
    if match["pct"]:
        value, unit = value / 100.0, ClaimUnit.FRACTION
    elif match["cur"]:
        value, unit = value * SCALES.get(match["scale"] or "", 1.0), ClaimUnit.USD
    return ParsedNumber(value, unit, origin[match.start()], origin[match.end() - 1] + 1)


def parse_numbers(quote: str) -> list[ParsedNumber]:
    mapped = normalise_with_map(quote)
    found = (_parsed(m, mapped.origin) for m in NUMBER.finditer(mapped.text))
    return [n for n in found if n is not None]


def year_mentions(quote: str) -> list[YearMention]:
    mapped = normalise_with_map(quote)
    years = [
        YearMention(int(m[1]), mapped.origin[m.start(1)], mapped.origin[m.end(1) - 1] + 1)
        for m in YEAR.finditer(mapped.text)
    ]
    years.extend(
        YearMention(2000 + int(m[1]), mapped.origin[m.start(1)], mapped.origin[m.end(1) - 1] + 1)
        for m in SHORT_FISCAL_YEAR.finditer(mapped.text)
    )
    return sorted(years, key=lambda y: y.start)


def claimed_year(period: str | None) -> int | None:
    if not period:
        return None
    years = year_mentions(period)
    return years[0].year if years else None


def has_fraction_character(quote: str) -> bool:
    return any(
        char == "\u2044" or unicodedata.name(char, "").startswith("VULGAR FRACTION")
        for char in quote
    )


def close(expected: float, found: float, unit: ClaimUnit) -> bool:
    if unit == ClaimUnit.FRACTION:
        return abs(expected - found) <= TOLERANCE
    return abs(expected - found) <= TOLERANCE * max(1.0, abs(expected))


def _digit_at(text: str, index: int) -> bool:
    return 0 <= index < len(text) and text[index].isdigit()


def _joined(text: str, inner: int, outer: int, step: int) -> bool:
    if not (0 <= inner < len(text) and 0 <= outer < len(text)):
        return False
    if text[inner] not in NUMBER_EDGE or text[outer] not in NUMBER_EDGE:
        return False
    if text[inner].isdigit() and text[outer].isdigit():
        return True
    if text[inner].isdigit():
        return _digit_at(text, outer + step)
    return text[outer].isdigit() and _digit_at(text, inner - step)


def _signed(text: str, start: int) -> bool:
    if not (_digit_at(text, start) or text[start : start + 1] == "$"):
        return False
    before = text[max(0, start - 2) : start].rstrip(" ")
    return before[-1:] in SIGNS


def cuts_a_number(text: str, span: tuple[int, int]) -> bool:
    start, end = span
    if _signed(text, start):
        return True
    return _joined(text, start, start - 1, -1) or _joined(text, end - 1, end, 1)
