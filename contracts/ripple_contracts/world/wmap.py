import hashlib
import math
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

from pydantic import Field, model_validator

from ripple_contracts.hashing import canonical_text
from ripple_contracts.world.base import (
    Name,
    Share,
    WorldModel,
    rationale_ok,
    require,
    sorted_unique,
)
from ripple_contracts.world.vocab import (
    Channel,
    ChannelDirection,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    Horizon,
)

type WMapVersion = Literal["wmap-1"]

W_MAP_VERSION: WMapVersion = "wmap-1"
W_MAP_SHA256 = "bb78fbdc605e6d04b179dc69e2a1c0f64521fd4466fa7767b140e1687969c775"

REACH_TARGET: Mapping[ChannelReach, float] = MappingProxyType(
    {
        ChannelReach.NO: 0.0,
        ChannelReach.UNLIKELY: 0.30,
        ChannelReach.POSSIBLE: 0.70,
        ChannelReach.YES: 1.00,
    }
)
STRENGTH_TARGET: Mapping[ChannelStrength, float] = MappingProxyType(
    {
        ChannelStrength.MUCH_WEAKER: 0.25,
        ChannelStrength.WEAKER: 0.50,
        ChannelStrength.TYPICAL: 1.00,
        ChannelStrength.STRONGER: 2.00,
        ChannelStrength.MUCH_STRONGER: 4.00,
    }
)
CONFIDENCE_WEIGHT: Mapping[Confidence, float] = MappingProxyType(
    {Confidence.LOW: 0.40, Confidence.MEDIUM: 0.75, Confidence.HIGH: 1.00}
)
SIGN_CERTAINTY = 0.94
FLIP_SHARE: Mapping[ChannelDirection, float] = MappingProxyType(
    {
        ChannelDirection.SAME_AS_HISTORY: 0.0,
        ChannelDirection.OPPOSITE: SIGN_CERTAINTY,
        ChannelDirection.UNCLEAR: 0.5,
    }
)
TIMING_H1_SHARE: Mapping[ChannelTiming, float] = MappingProxyType(
    {
        ChannelTiming.SAME_SESSION: 1.00,
        ChannelTiming.NEXT_SESSION: 0.50,
        ChannelTiming.GRADUAL: 0.25,
    }
)


class ChannelJudgement(WorldModel):
    version_id: Name
    channel: Channel
    reach: ChannelReach
    direction: ChannelDirection
    strength: ChannelStrength
    timing: ChannelTiming | None
    confidence: Confidence
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "ChannelJudgement":
        require(rationale_ok(self.rationale), "a rationale has no digits, symbols or links")
        require(sorted_unique(self.evidence_ids), "evidence ids must be sorted and unique")
        return self


class ChannelModifier(WorldModel):
    active: bool
    p_reach: Share
    p_flip: Share
    gain: float = Field(ge=0.0, allow_inf_nan=False)
    h1_share: Share
    weight: Share


def neutral_modifier() -> ChannelModifier:
    return ChannelModifier(active=True, p_reach=1.0, p_flip=0.0, gain=1.0, h1_share=1.0, weight=0.0)


def neutral_judgement(version_id: str, channel: Channel, reach: ChannelReach) -> ChannelJudgement:
    return ChannelJudgement(
        version_id=version_id,
        channel=channel,
        reach=reach,
        direction=ChannelDirection.SAME_AS_HISTORY,
        strength=ChannelStrength.TYPICAL,
        timing=None,
        confidence=Confidence.LOW,
        rationale="No verified source; the channel follows history.",
    )


def channel_modifier(judgement: ChannelJudgement) -> ChannelModifier:
    weight = CONFIDENCE_WEIGHT[judgement.confidence]
    if judgement.reach is ChannelReach.NO:
        return ChannelModifier(
            active=False, p_reach=0.0, p_flip=0.0, gain=0.0, h1_share=1.0, weight=weight
        )
    reach = REACH_TARGET[judgement.reach]
    timing = judgement.timing
    share = 1.0 if timing is None else TIMING_H1_SHARE[timing]
    return ChannelModifier(
        active=True,
        p_reach=reach + (1.0 - weight) * (1.0 - reach),
        p_flip=weight * FLIP_SHARE[judgement.direction],
        gain=math.pow(STRENGTH_TARGET[judgement.strength], weight),
        h1_share=1.0 - weight * (1.0 - share),
        weight=weight,
    )


def is_neutral(modifier: ChannelModifier) -> bool:
    plain = modifier.active and modifier.p_reach == 1.0 and modifier.p_flip == 0.0
    return plain and modifier.gain == 1.0 and modifier.h1_share == 1.0


def expected_multiplier(modifier: ChannelModifier, horizon: Horizon) -> float:
    if not modifier.active:
        return 0.0
    share = modifier.h1_share if horizon is Horizon.H1 else 1.0
    return modifier.p_reach * modifier.gain * (1.0 - 2.0 * modifier.p_flip) * share


def _plain[K: StrEnum](table: Mapping[K, float]) -> dict[str, object]:
    return {key.value: value for key, value in table.items()}


def wmap_tables() -> dict[str, dict[str, object]]:
    return {
        "version": {"value": W_MAP_VERSION},
        "reach_target": _plain(REACH_TARGET),
        "reach_no_is_absolute": {"value": True},
        "strength_target": _plain(STRENGTH_TARGET),
        "confidence_weight": _plain(CONFIDENCE_WEIGHT),
        "sign_certainty": {"value": SIGN_CERTAINTY},
        "flip_share": _plain(FLIP_SHARE),
        "timing_h1_share": _plain(TIMING_H1_SHARE),
    }


def wmap_sha256() -> str:
    return hashlib.sha256(canonical_text(wmap_tables()).encode("utf-8")).hexdigest()
