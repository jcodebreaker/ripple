from collections.abc import Iterable, Sequence

from ripple_contracts.evidence import find_span
from ripple_contracts.models import Entity
from ripple_research.text.names import mention_positions

WINDOW_CHARS = 12_000
LEAD_IN_CHARS = 2_000
MAX_WINDOWS_PER_DOCUMENT = 3
MIN_HINT_CHARS = 4
FIGURE_REACH = 300


def _hint_positions(text: str, hints: Iterable[str]) -> list[int]:
    found = []
    for hint in hints:
        if len(hint.strip()) >= MIN_HINT_CHARS and (span := find_span(text, hint)) is not None:
            found.append(span[0])
    return sorted(found)


def _near_a_figure(text: str, position: int) -> bool:
    return "%" in text[max(0, position - FIGURE_REACH) : position + FIGURE_REACH]


def _split(
    text: str, entities: Sequence[Entity], filers: set[str]
) -> tuple[list[Entity], list[Entity]]:
    counterparties = [e for e in entities if e.entity_id not in filers]
    if filers or len(counterparties) < 2:
        return counterparties, [e for e in entities if e.entity_id in filers]
    counts = {e.entity_id: len(mention_positions(text, e)) for e in counterparties}
    presumed = max(counterparties, key=lambda e: (counts[e.entity_id], e.entity_id))
    return [e for e in counterparties if e is not presumed], [presumed]


def window_anchors(
    text: str, entities: Sequence[Entity], filers: set[str], hints: Iterable[str] = ()
) -> list[int]:
    counterparties, others = _split(text, entities, filers)
    mentions = sorted({p for e in counterparties for p in mention_positions(text, e)})
    ranked = _hint_positions(text, hints)
    ranked.extend(p for p in mentions if _near_a_figure(text, p))
    ranked.extend(mentions)
    ranked.extend(sorted({p for e in others for p in mention_positions(text, e)}))
    return list(dict.fromkeys(ranked))


def extraction_windows(
    text: str, entities: Sequence[Entity], filers: set[str], hints: Iterable[str] = ()
) -> list[str]:
    if len(text) <= WINDOW_CHARS:
        return [text]
    spans: list[tuple[int, int]] = []
    for anchor in window_anchors(text, entities, filers, hints):
        if len(spans) >= MAX_WINDOWS_PER_DOCUMENT:
            break
        if any(start <= anchor < end for start, end in spans):
            continue
        start = max(0, min(anchor - LEAD_IN_CHARS, len(text) - WINDOW_CHARS))
        spans.append((start, start + WINDOW_CHARS))
    return [text[s:e] for s, e in spans] or [text[:WINDOW_CHARS]]
