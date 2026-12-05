import re

SCAN_CHARS = 3_000
BOUNDARY = re.compile(r"(?<!\.\.)[.!?](?=\s|$)|\n\s*\n|\n(?=\s*(?:[-*\u2022|]|\d+\.\s))")
ABBREVIATIONS = frozenset(
    {
        "approx",
        "co",
        "corp",
        "dept",
        "dr",
        "e.g",
        "est",
        "etc",
        "fig",
        "i.e",
        "inc",
        "incl",
        "jr",
        "ltd",
        "mr",
        "mrs",
        "ms",
        "no",
        "nos",
        "sr",
        "st",
        "u.s",
        "vs",
    }
)
WORD_BEFORE = re.compile(r"([A-Za-z](?:[A-Za-z.]*[A-Za-z])?)$")
HEADING = re.compile(
    r"(?m)^[ \t]*(?=[A-Z])(?i:customer concentrations?"
    r"|concentrations?(?: of (?:credit )?risks?)?|(?:major|significant|key) customers"
    r"|customers)[ \t]*:?[ \t]*(?=\n)"
)
HEADING_LINE_CHARS = 40
TERMINAL = ".!?"
NARROW_BOUNDARY = re.compile(
    r"\.{3}|\u2026|[|\t;]|\n\s*\n|\n(?=\s*(?:[-*\u2022|]|\d+\.\s))"
    rf"|\n(?=[ \t]*[A-Z][^\n.!?]{{0,{HEADING_LINE_CHARS - 1}}}(?:\n|$))"
    r"|[.!?][\"')\]\u201d\u2019]*(?=\s*[\"'(\[\u201c\u2018]?[A-Z])"
)
GAP = re.compile(r"[\s.!?\"')\]\u201d\u2019]*")


def _after_a_break(text: str, start: int) -> bool:
    if start == 0:
        return True
    line = text[text.rfind("\n", 0, start - 1) + 1 : start - 1].rstrip()
    return not line or line[-1] in TERMINAL


def _headings(text: str, low: int, high: int) -> list[tuple[int, int]]:
    found = HEADING.finditer(text, low, high)
    return [(m.end(), m.end() + 1) for m in found if _after_a_break(text, m.start())]


def _boundaries(text: str, low: int, high: int) -> list[tuple[int, int]]:
    marks = [
        (low + m.start(), low + m.end())
        for m in BOUNDARY.finditer(text[low:high])
        if _is_boundary_at(text, low, m)
    ]
    return marks + _headings(text, low, high)


def _is_boundary_at(text: str, low: int, match: re.Match[str]) -> bool:
    if match[0] != ".":
        return True
    position = low + match.start()
    word = WORD_BEFORE.search(text[max(0, position - 12) : position])
    if word is None:
        return True
    return len(word[1]) > 1 and word[1].lower() not in ABBREVIATIONS


def sentence_bounds(text: str, position: int) -> tuple[int, int]:
    low = max(0, position - SCAN_CHARS)
    high = min(len(text), position + SCAN_CHARS)
    marks = _boundaries(text, low, high)
    start = max((end for begin, end in marks if begin < position), default=low)
    end = min((begin + 1 for begin, _ in marks if begin >= position), default=high)
    return start, end


def narrow_bounds(text: str, position: int) -> tuple[int, int]:
    low = max(0, position - SCAN_CHARS)
    high = min(len(text), position + SCAN_CHARS)
    marks = [(low + m.start(), low + m.end()) for m in NARROW_BOUNDARY.finditer(text[low:high])]
    marks += _headings(text, low, high)
    start = max((end for begin, end in marks if end <= position), default=low)
    end = min((begin for begin, _ in marks if begin >= position), default=high)
    return start, end


def covers(text: str, narrow: tuple[int, int], wide: tuple[int, int]) -> bool:
    before = text[wide[0] : narrow[0]]
    after = text[narrow[1] : wide[1]]
    return GAP.fullmatch(before) is not None and GAP.fullmatch(after) is not None


def previous_sentence(text: str, start: int) -> str:
    head = text[:start].rstrip().rstrip(".!?").rstrip()
    if not head:
        return ""
    return text[sentence_bounds(text, len(head) - 1)[0] : start]
