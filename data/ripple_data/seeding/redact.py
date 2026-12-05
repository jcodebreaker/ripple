import re
from collections.abc import Iterator

REDACTED = "[redacted]"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
OBFUSCATED_EMAIL = re.compile(
    r"\b[\w.+-]+(?:\s+dot\s+[\w-]+)*\s*(?:\[at\]|\(at\)|\s+at\s+)\s*[\w-]+"
    r"(?:\s*(?:\[dot\]|\(dot\)|\s+dot\s+|\.)\s*[\w-]+)*"
    r"\s*(?:\[dot\]|\(dot\)|\s+dot\s+|\.)\s*[a-z]{2,3}\b",
    re.IGNORECASE,
)
OBFUSCATION_MARKS = re.compile(r"\[at\]|\(at\)|\bdot\b|\[dot\]|\(dot\)", re.IGNORECASE)
END = r"(?![\w/-]|[.,]\d)"
START = r"(?<![\w.,/$+-])"
PLUS_PHONE = re.compile(r"\+\d{1,3}(?:[ \t\n.\-]?(?:\(\d{1,4}\)\d{0,4}|\d{1,8})){2,6}" + END)
PAREN_PHONE = re.compile(
    START + r"(?:\(\d{1,4}-\d{1,4}\)\s?\d{3,4}[ .\-]?\d{3,4}|\(\d{3}\)\s?\d{3}[ .\-]\d{4}|"
    r"\(\d{2,4}\)\s\d{1,2}\s\d{3,4}\s\d{4}|\(0\d{1,3}\)\s?\d{3,4}[ .\-]\d{4})" + END
)
NANP_PHONE = re.compile(START + r"(?:1[ .\-])?\d{3}[ .\-]\d{3}[ .\-]\d{4}" + END)
DASHED_PHONE = re.compile(START + r"\d{1,4}(?:[.\-]\d{1,8}){1,4}" + END)
LABELLED_PHONE = re.compile(
    r"(?:\b(?:tel(?:ephone)?|phone|mobile|cell|fax)\b\.?\s*:?|\b[TMF]:)\s*"
    r"(?P<number>[+(]?\d[\d ().\-/]{5,}\d)",
    re.IGNORECASE,
)
EXTENSION = re.compile(r"\b[Ee]xt\.?\s*\d{2,7}\b")
MIN_PHONE_DIGITS = 10
MIN_SHAPED_DIGITS = 7
HEADING = re.compile(
    r"^(?P<label>[^:\n]{0,40}?(?:\b(?:contacts?|spokesperson|for (?:further|more) information|"
    r"media relations|investor relations|investors|media|press|corporate communications?|"
    r"public relations)\b[\s,&]*)+:?)(?P<rest>.*)$",
    re.IGNORECASE,
)
SPACES = "\u00a0\u2007\u2009\u202f"
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2212\ufe63\uff0d"
PLAIN = str.maketrans(SPACES + DASHES, " " * len(SPACES) + "-" * len(DASHES))
ROLE_LINE = re.compile(
    r"^(?P<name>[A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){1,3}),\s*(?P<role>(?i:media relations|"
    r"investor relations|corporate communications?|public relations|press|media|investors|"
    r"spokesperson)\b(?:,.*)?)$"
)
NAME_LINE = re.compile(r"^[A-Z][\w'.&-]*(?:,?\s+[A-Z&][\w'.&-]*){1,5}$")
MAX_HEADING = 40
MAX_BLOCK_LINE = 80
MAX_GAP_LINES = 8


def _digits(text: str) -> int:
    return sum(c.isdigit() for c in text)


def _email_spans(text: str) -> Iterator[tuple[int, int]]:
    for found in EMAIL.finditer(text):
        yield found.span()
    for found in OBFUSCATED_EMAIL.finditer(text):
        if OBFUSCATION_MARKS.search(found.group(0)):
            yield found.span()


def _spans(raw: str) -> Iterator[tuple[int, int]]:
    text = raw.translate(PLAIN)
    yield from _email_spans(text)
    for found in LABELLED_PHONE.finditer(text):
        if _digits(found.group("number")) >= MIN_SHAPED_DIGITS:
            yield found.span("number")
    for pattern in (PLUS_PHONE, PAREN_PHONE, NANP_PHONE):
        for found in pattern.finditer(text):
            if _digits(found.group(0)) >= MIN_SHAPED_DIGITS:
                yield found.span()
    for found in DASHED_PHONE.finditer(text):
        if _digits(found.group(0)) >= MIN_PHONE_DIGITS:
            yield found.span()
    for found in EXTENSION.finditer(text):
        yield found.span()


def _merged(text: str) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(_spans(text)):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def personal_data(text: str) -> list[str]:
    return [text[start:end] for start, end in _merged(text)]


def _scrub(text: str) -> str:
    pieces = []
    last = 0
    for start, end in _merged(text):
        pieces += [text[last:start], REDACTED]
        last = end
    return "".join([*pieces, text[last:]])


def _has_data(line: str) -> bool:
    return REDACTED in line or bool(personal_data(line))


def _block_end(lines: list[str], start: int) -> int | None:
    last: int | None = None
    gap = 0
    for index in range(start + 1, len(lines)):
        line = lines[index].strip()
        if len(line) > MAX_BLOCK_LINE:
            break
        if not line:
            continue
        if _has_data(line):
            last, gap = index, 0
            continue
        gap += 1
        if gap > MAX_GAP_LINES:
            break
    return last


def _rest_goes(label: str, rest: str, block: bool) -> bool:
    if not rest or rest == REDACTED:
        return False
    named = label.endswith(":") and NAME_LINE.match(rest) is not None
    return block or named or _has_data(rest)


def _strip_heading(lines: list[str], index: int) -> int:
    line = lines[index].strip()
    heading = HEADING.match(line) if len(line) <= MAX_BLOCK_LINE else None
    if heading is None:
        return index + 1
    label, rest = heading.group("label").rstrip(), heading.group("rest").strip()
    if rest and not label.endswith(":") and not _has_data(rest):
        return index + 1
    end = _block_end(lines, index) if len(label) <= MAX_HEADING else None
    if _rest_goes(label, rest, end is not None):
        lines[index] = f"{label} {REDACTED}"
    if end is None:
        return index + 1
    for inner in range(index + 1, end + 1):
        if lines[inner].strip():
            lines[inner] = REDACTED
    return end + 1


def _strip_role_name(line: str) -> str:
    found = ROLE_LINE.match(line.strip())
    if found is None:
        return line
    return f"{REDACTED}, {found.group('role')}"


def _strip_contact_names(text: str) -> str:
    lines = [_strip_role_name(line) for line in text.split("\n")]
    index = 0
    while index < len(lines):
        index = _strip_heading(lines, index)
    return "\n".join(lines)


def redact(text: str) -> str:
    return _strip_contact_names(_scrub(text))
