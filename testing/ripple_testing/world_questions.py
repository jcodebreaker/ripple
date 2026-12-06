from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Expect(_Strict):
    kind: Literal["event", "refusal", "unresolved"]
    reason: str | None = None
    event_type: str | None = None
    features: dict[str, str] | None = None
    actors: list[str] | None = None
    region: str | None = None
    named_targets: list[str] | None = None
    scope: str | None = None
    versions: list[str] | None = None
    notes: list[str] | None = None


class QuestionCase(_Strict):
    id: str
    tags: list[str]
    question: str
    expect: Expect


class QuestionSet(_Strict):
    as_of: date
    shifts: dict[str, dict[str, dict[str, int]]]
    questions: list[QuestionCase]

    def case(self, case_id: str) -> QuestionCase:
        found = next((c for c in self.questions if c.id == case_id), None)
        if found is None:
            raise KeyError(case_id)
        return found


@cache
def load_question_set(path: Path) -> QuestionSet:
    return QuestionSet.model_validate_json(path.read_text("utf-8"))
