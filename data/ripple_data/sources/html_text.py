import re

from lxml import etree, html

BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "tr",
        "li",
        "ul",
        "ol",
        "table",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
        "header",
        "footer",
        "blockquote",
        "pre",
        "hr",
        "dt",
        "dd",
    }
)
CELL_TAGS = frozenset({"td", "th"})
SKIP_TAGS = frozenset({"script", "style", "head", "noscript", "template"})
HIDDEN = re.compile(r"display\s*:\s*none", re.IGNORECASE)
SPACES = re.compile(r"[ \t\r\f\v\u00a0\u2002\u2003\u2009\u200b]+")
BLANK_LINES = re.compile(r"\n{3,}")


def _local_name(element: etree._Element) -> str:
    tag: object = element.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()


def _skipped(element: etree._Element) -> bool:
    if _local_name(element) in SKIP_TAGS:
        return True
    return HIDDEN.search(str(element.get("style") or "")) is not None


def _walk(element: etree._Element, parts: list[str]) -> None:
    name = _local_name(element)
    if not name or _skipped(element):
        return
    breaks = name in BLOCK_TAGS
    if breaks:
        parts.append("\n")
    if element.text:
        parts.append(element.text)
    for child in element:
        _walk(child, parts)
        if child.tail:
            parts.append(child.tail)
    if breaks:
        parts.append("\n")
    elif name in CELL_TAGS:
        parts.append(" ")


def tidy_text(raw: str) -> str:
    lines = (SPACES.sub(" ", line).strip() for line in raw.replace("\r\n", "\n").split("\n"))
    joined = "\n".join(lines)
    return BLANK_LINES.sub("\n\n", joined).strip() + "\n"


def _parser_for(markup: bytes) -> html.HTMLParser:
    try:
        markup.decode("utf-8")
    except UnicodeDecodeError:
        return html.HTMLParser()
    return html.HTMLParser(encoding="utf-8")


def html_to_text(markup: bytes) -> str:
    root = html.fromstring(markup, parser=_parser_for(markup))
    parts: list[str] = []
    _walk(root, parts)
    return tidy_text("".join(parts))
