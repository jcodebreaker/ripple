import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from ripple_contracts.enums import Onset, ShockClass, Successor
from ripple_contracts.evidence import normalise
from ripple_contracts.models import Entity
from ripple_research.errors import UnsupportedQuestionError
from ripple_research.text.names import first_mention

KEY_PERSON = re.compile(
    r"\b(ceo|chief executive|founder|leaves|left|resigns|steps down|departure)\b"
)
SPEND_VERB = re.compile(r"\b(cut|cuts|reduce|reduces|slash|slashes)\b")
SPEND_OBJECT = re.compile(r"\b(capex|spending|spend|orders)\b")
PERCENT = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:%|percent\b|per cent\b)")
PLANNED = re.compile(r"\b(planned|retire|retires|retirement|succession|guided|guides)\b")
OUTSIDER = re.compile(r"\b(outsider|outside hire|external)\b")
DEFAULT_CUT = 0.20


@dataclass(frozen=True)
class ParsedQuestion:
    shock_class: ShockClass
    target: Entity
    onset: Onset
    successor: Successor | None
    magnitude: float | None
    notes: list[str] = field(default_factory=list)


def question_percentages(question: str) -> list[float]:
    return [float(m[1]) / 100.0 for m in PERCENT.finditer(normalise(question))]


def shock_class_of(folded: str) -> ShockClass:
    if KEY_PERSON.search(folded):
        return ShockClass.KEY_PERSON_DEPARTURE
    if SPEND_VERB.search(folded) and SPEND_OBJECT.search(folded):
        return ShockClass.CUSTOMER_SPEND_CUT
    raise UnsupportedQuestionError(
        "Ripple handles a company's chief executive leaving or a company cutting its spending"
    )


def _magnitude(question: str, notes: list[str]) -> float:
    found = question_percentages(question)
    if not found:
        notes.append("No cut size given; assuming 20%.")
        return DEFAULT_CUT
    if not 0.0 < found[0] <= 1.0:
        raise UnsupportedQuestionError("the cut size must be between 0% and 100%")
    return found[0]


def parse_question(question: str, entities: Iterable[Entity]) -> ParsedQuestion:
    folded = normalise(question)
    shock_class = shock_class_of(folded)
    target = first_mention(question, entities)
    if target is None:
        raise UnsupportedQuestionError("the question names no company in the research universe")
    notes: list[str] = []
    onset = Onset.PLANNED if PLANNED.search(folded) else Onset.SUDDEN
    if shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        return ParsedQuestion(shock_class, target, onset, None, _magnitude(question, notes), notes)
    successor = Successor.OUTSIDER if OUTSIDER.search(folded) else Successor.INSIDER
    if successor == Successor.INSIDER and not re.search(r"\binsider\b", folded):
        notes.append("No successor named; assuming an insider takes over.")
    return ParsedQuestion(shock_class, target, onset, successor, None, notes)
