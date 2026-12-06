import re
from dataclasses import dataclass

SUFFIX = (
    r"(?:Inc|Incorporated|Corp|Corporation|Company|Co|LLC|L\.L\.C|Ltd|Limited|GmbH|B\.V|N\.V"
    r"|S\.A|S\.A\.S|SAS|S\.r\.l|S\.R\.L|Pte\.? Ltd|K\.K|G\.K|GK|AB|Oy|AG|Pty\.? Ltd|plc|PLC"
    r"|L\.P|LP|ULC|Sdn\.? Bhd|Kft|S\. de R\.L\. de C\.V|Ltda|SRL|Sp\. z o\.o|A/S|ApS|SE)"
)
LINE = re.compile(rf"^(?P<name>[A-Z0-9][^\t]{{1,118}}?\b{SUFFIX}\.?)(?:[\s,]+(?P<rest>.*))?$")
HEADER_WORDS = ("subsidiar", "jurisdiction", "exhibit", "organization", "incorporation")
MAX_REST_WORDS = 6


@dataclass(frozen=True)
class ExhibitLine:
    name: str
    span: tuple[int, int]


def _line(text: str, start: int, raw: str) -> ExhibitLine | None:
    stripped = raw.strip()
    lowered = stripped.casefold()
    if not stripped or any(lowered.startswith(w) for w in HEADER_WORDS):
        return None
    found = LINE.match(stripped)
    if found is None:
        return None
    rest = found["rest"] or ""
    if len(rest.split()) > MAX_REST_WORDS or re.search(SUFFIX + r"\b", rest):
        return None
    offset = start + raw.index(stripped)
    name = found["name"]
    return ExhibitLine(name=name, span=(offset, offset + len(name)))


def subsidiary_lines(text: str) -> list[ExhibitLine]:
    found: list[ExhibitLine] = []
    position = 0
    for raw in text.splitlines(keepends=True):
        line = _line(text, position, raw)
        if line is not None and line.name not in {f.name for f in found}:
            found.append(line)
        position += len(raw)
    return found
