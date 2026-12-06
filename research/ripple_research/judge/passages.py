import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from ripple_contracts.judgement import ShockPassage
from ripple_contracts.models import Shock

MAX_DOC_CHARS = 12_000
MAX_DOCS = 3
TABLE_DIGIT_SHARE = 0.30
MIN_PARAGRAPH_CHARS = 40
PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
CLASS_SENTENCES = {
    "key_person_departure": "The shock is the departure of a key person at {hub}.",
    "customer_spend_cut": "The shock is a cut in spending by {hub}.",
}
ONSET_SENTENCES = {
    "sudden": "The change is sudden and unplanned.",
    "planned": "The change is planned and announced in advance.",
}
SUCCESSOR_SENTENCES = {
    "insider": "The successor comes from inside the company.",
    "outsider": "The successor comes from outside the company.",
    "unnamed": "No successor has been named.",
}


@dataclass(frozen=True)
class Paragraph:
    start: int
    end: int
    text: str


def passage_id(index: int) -> str:
    return f"sp{index + 1}"


def numbered(texts: Sequence[str]) -> list[ShockPassage]:
    return [ShockPassage(passage_id=passage_id(i), text=t) for i, t in enumerate(texts)]


def hypothetical_texts(shock: Shock, hub_name: str) -> list[str]:
    texts = [
        CLASS_SENTENCES.get(shock.shock_class, "The shock concerns {hub}.").format(hub=hub_name),
        f"The company at the centre of the shock is {hub_name}.",
        ONSET_SENTENCES[shock.onset],
    ]
    if shock.successor is not None:
        texts.append(SUCCESSOR_SENTENCES[shock.successor])
    if shock.magnitude is not None:
        texts.append(f"Assumed size of the cut: {shock.magnitude * 100:g} percent.")
    texts.append(f"The user's question: {shock.question}")
    return texts


def _digit_share(text: str) -> float:
    visible = [c for c in text if not c.isspace()]
    if not visible:
        return 1.0
    return sum(c.isdigit() for c in visible) / len(visible)


def paragraphs(text: str) -> Iterator[Paragraph]:
    position = 0
    for match in [*PARAGRAPH_BREAK.finditer(text), None]:
        end = match.start() if match is not None else len(text)
        raw = text[position:end]
        stripped = raw.strip()
        if stripped:
            start = position + raw.index(stripped)
            yield Paragraph(start, start + len(stripped), stripped)
        if match is not None:
            position = match.end()


def is_table_like(text: str) -> bool:
    return _digit_share(text) > TABLE_DIGIT_SHARE


def document_paragraphs(text: str, max_chars: int = MAX_DOC_CHARS) -> list[Paragraph]:
    kept: list[Paragraph] = []
    used = 0
    for paragraph in paragraphs(text):
        if len(paragraph.text) < MIN_PARAGRAPH_CHARS or is_table_like(paragraph.text):
            continue
        if used + len(paragraph.text) > max_chars:
            break
        kept.append(paragraph)
        used += len(paragraph.text)
    return kept


def direction_text(hub_name: str, direction: Literal["up", "down"]) -> str:
    moved = "rose sharply" if direction == "up" else "fell sharply"
    return f"{hub_name} shares {moved} on the day."


def earnings_text(hub_name: str, earnings: bool) -> str:
    if earnings:
        return f"The day is one of {hub_name}'s earnings sessions."
    return f"The day is not one of {hub_name}'s earnings sessions."
