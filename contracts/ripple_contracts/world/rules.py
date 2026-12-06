import math
from collections.abc import Mapping, Sequence

from pydantic import Field, model_validator

from ripple_contracts.world.base import Name, WorldModel, require, sorted_unique
from ripple_contracts.world.vocab import CONFIDENCE_ORDER, Confidence, EventType, NewsCall, Spread

SPREAD_SIZE_RATIO = 2.0
SPREAD_ZERO = 1e-6
NEWS_MIN_CONFIDENCE = Confidence.MEDIUM
RECORD_STREAM_PREFIX = "record"


class RecordRule(WorldModel):
    gamma: float = Field(gt=0.0, allow_inf_nan=False)
    min_events: int = Field(default=3, ge=1)
    k: float = Field(default=4.0, gt=0.0, allow_inf_nan=False)
    cap: float = Field(default=0.6, gt=0.0, le=1.0)


DEFAULT_RECORD_RULE = RecordRule(gamma=1.0, min_events=3, k=4.0, cap=0.6)


def feature_mismatches(
    version_type: EventType,
    version_features: Mapping[str, str],
    event_type: EventType,
    event_features: Mapping[str, str],
) -> int:
    if version_type is not event_type:
        return len(version_features) + 1
    return sum(1 for k in sorted(version_features) if event_features.get(k) != version_features[k])


def match_weight(mismatches: int, gamma: float) -> float:
    if mismatches < 0:
        raise ValueError("mismatches cannot be negative")
    return math.exp(-gamma * mismatches)


def record_weight(matches: Sequence[float], rule: RecordRule) -> float:
    if any(not 0.0 <= m <= 1.0 for m in matches):
        raise ValueError("match weights lie in [0, 1]")
    if len(matches) < rule.min_events:
        return 0.0
    n_eff = math.fsum(matches)
    return min(rule.cap, n_eff / (n_eff + rule.k))


def analogue_probabilities(matches: Mapping[str, float]) -> list[tuple[str, float]]:
    total = math.fsum(matches.values())
    if not matches or total <= 0.0 or any(m < 0.0 for m in matches.values()):
        raise ValueError("analogue draws need positive match weights")
    return [(event_id, matches[event_id] / total) for event_id in sorted(matches)]


def record_stream(target_id: str) -> str:
    return f"{RECORD_STREAM_PREFIX}:{target_id}"


def takes_record_path(has_entry: bool, weight: float, u: float) -> bool:
    return has_entry and u < weight


def spread_category(p50s: Sequence[float]) -> Spread:
    values = [0.0 if abs(v) < SPREAD_ZERO else v for v in p50s]
    if any(v > 0.0 for v in values) and any(v < 0.0 for v in values):
        return Spread.DIFFER_IN_DIRECTION
    sizes = [abs(v) for v in values]
    if sizes and max(sizes) > SPREAD_SIZE_RATIO * min(sizes):
        return Spread.DIFFER_IN_SIZE
    return Spread.AGREE


class NewsVersionCall(WorldModel):
    version_id: Name
    call: NewsCall
    confidence: Confidence
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ordered(self) -> "NewsVersionCall":
        require(sorted_unique(self.evidence_ids), "evidence ids must be sorted and unique")
        return self


def news_lead(calls: Sequence[NewsVersionCall]) -> str | None:
    floor = CONFIDENCE_ORDER.index(NEWS_MIN_CONFIDENCE)
    leads = [
        c.version_id
        for c in calls
        if c.call is NewsCall.POINTS_TO and CONFIDENCE_ORDER.index(c.confidence) >= floor
    ]
    return leads[0] if len(leads) == 1 else None


class NewsReading(WorldModel):
    version_id: Name | None
    per_version: list[NewsVersionCall]

    @model_validator(mode="after")
    def _lead(self) -> "NewsReading":
        ids = [c.version_id for c in self.per_version]
        require(sorted_unique(ids), "news calls must be sorted by version id and unique")
        require(self.version_id == news_lead(self.per_version), "the lead must follow the rule")
        return self
