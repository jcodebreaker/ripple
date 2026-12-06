import statistics
from collections import Counter
from collections.abc import Hashable, Sequence

from ripple_contracts.enums import (
    Direction,
    JudgeConfidence,
    Mechanism,
    Reach,
    SectorCall,
    SectorStrength,
)
from ripple_contracts.judgement import STRENGTH_ORDER, LinkJudgement, SectorJudgement

MIN_VALID_SAMPLES = 2
MIN_CITING_SAMPLES = 2
WIDE_STRENGTH_SPAN = 2
REACH_ORDER: tuple[Reach, ...] = (Reach.NO, Reach.UNLIKELY, Reach.POSSIBLE, Reach.YES)
CONFIDENCE_ORDER: tuple[JudgeConfidence, ...] = (
    JudgeConfidence.LOW,
    JudgeConfidence.MEDIUM,
    JudgeConfidence.HIGH,
)
SECTOR_STRENGTH_ORDER: tuple[SectorStrength, ...] = (
    SectorStrength.WEAKER,
    SectorStrength.TYPICAL,
    SectorStrength.STRONGER,
)
MECHANISM_TEXT: dict[Mechanism, str] = {
    Mechanism.DEMAND_VOLUME: "The shock changes how much this company sells through the link.",
    Mechanism.PRICING: "The shock changes the prices or margins on this link.",
    Mechanism.SUPPLY_CONSTRAINT: "The shock bears on a supply bottleneck along this link.",
    Mechanism.SHARE_SHIFT: "The shock may move business between these rivals.",
    Mechanism.READ_ACROSS: "Investors may read the news as telling them about this company too.",
    Mechanism.FINANCING: "The shock bears on funding or credit along this link.",
    Mechanism.NOT_AFFECTED: "The shock does not appear to touch this link.",
    Mechanism.MIXED: "The shock reaches this link through more than one channel.",
}
SECTOR_TEXT = "The model's reading of how the wider group moves with this shock."
NO_READING_TEXT = "No checked model reading is available for this link."


def ordinal_median[T](values: Sequence[T], order: Sequence[T]) -> T:
    return order[statistics.median_low([order.index(v) for v in values])]


def majority[T: Hashable](values: Sequence[T]) -> T | None:
    value, count = Counter(values).most_common(1)[0]
    return value if 2 * count > len(values) else None


def lower(confidence: JudgeConfidence) -> JudgeConfidence:
    return CONFIDENCE_ORDER[max(0, CONFIDENCE_ORDER.index(confidence) - 1)]


def agreed_ids(lists: Sequence[Sequence[str]]) -> list[str]:
    counts = Counter(i for ids in lists for i in set(ids))
    return sorted(i for i, n in counts.items() if n >= MIN_CITING_SAMPLES)


def link_disagreement(samples: Sequence[LinkJudgement]) -> bool:
    levels = [STRENGTH_ORDER.index(s.strength) for s in samples]
    split = len({s.direction for s in samples}) > 1
    return split or max(levels) - min(levels) >= WIDE_STRENGTH_SPAN


def aggregate_link(samples: Sequence[LinkJudgement]) -> tuple[LinkJudgement, bool]:
    reach = ordinal_median([s.reach for s in samples], REACH_ORDER)
    strength = ordinal_median([s.strength for s in samples], STRENGTH_ORDER)
    direction = majority([s.direction for s in samples]) or Direction.UNCLEAR
    mechanism = majority([s.mechanism for s in samples]) or Mechanism.MIXED
    confidence = ordinal_median([s.confidence for s in samples], CONFIDENCE_ORDER)
    disagree = link_disagreement(samples)
    if disagree:
        confidence = lower(confidence)
    key = (reach, direction, strength)
    kept = next((s for s in samples if (s.reach, s.direction, s.strength) == key), None)
    judgement = LinkJudgement(
        edge_id=samples[0].edge_id,
        reach=reach,
        direction=direction,
        strength=strength,
        timing=majority([s.timing for s in samples]),
        confidence=confidence,
        mechanism=mechanism,
        rationale=kept.rationale if kept is not None else MECHANISM_TEXT[mechanism],
        link_evidence_ids=agreed_ids([s.link_evidence_ids for s in samples]),
        passage_ids=agreed_ids([s.passage_ids for s in samples]),
    )
    return judgement, disagree


def aggregate_sector(
    samples: Sequence[SectorJudgement], neutral_call: SectorCall
) -> tuple[SectorJudgement, bool]:
    call = majority([s.call for s in samples])
    strength = ordinal_median([s.strength for s in samples], SECTOR_STRENGTH_ORDER)
    confidence = ordinal_median([s.confidence for s in samples], CONFIDENCE_ORDER)
    disagree = call is None
    if disagree:
        confidence = lower(confidence)
    final_call = call if call is not None else neutral_call
    kept = next((s for s in samples if (s.call, s.strength) == (final_call, strength)), None)
    judgement = SectorJudgement(
        call=final_call,
        strength=strength,
        confidence=confidence,
        rationale=kept.rationale if kept is not None else SECTOR_TEXT,
        passage_ids=agreed_ids([s.passage_ids for s in samples]),
    )
    return judgement, disagree
