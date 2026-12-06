import hashlib
import json
from typing import Literal

from pydantic import Field

from ripple_contracts.enums import (
    Direction,
    JudgeConfidence,
    JudgedTiming,
    Mechanism,
    Reach,
    SectorCall,
    SectorStrength,
    Strength,
)
from ripple_contracts.judgement import LinkJudgement, SectorJudgement
from ripple_research.backends.request import output_schema
from ripple_research.schemas import Output

RATIONALE_HELP = (
    "One plain sentence, at most 240 characters, with no digits, no percent or currency "
    "signs and no web addresses."
)


class LinkReading(Output):
    edge_id: str
    reach: Reach
    direction: Direction
    strength: Strength
    timing: JudgedTiming
    confidence: JudgeConfidence
    mechanism: Mechanism
    rationale: str = Field(description=RATIONALE_HELP)
    link_evidence_ids: list[str]
    passage_ids: list[str]

    def judgement(self) -> LinkJudgement:
        return LinkJudgement.model_validate(self.model_dump())


class SectorReading(Output):
    call: SectorCall
    strength: SectorStrength
    confidence: JudgeConfidence
    rationale: str = Field(description=RATIONALE_HELP)
    passage_ids: list[str]

    def judgement(self) -> SectorJudgement:
        return SectorJudgement.model_validate(self.model_dump())


class JudgeBatchOutput(Output):
    links: list[LinkReading]
    sector: SectorReading | None


class RecallAnswer(Output):
    knows: Literal["yes", "no"]
    direction: Literal["up", "down", "unknown"]


def schema_sha256() -> str:
    text = json.dumps(output_schema(JudgeBatchOutput), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
