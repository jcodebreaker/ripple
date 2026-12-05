from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StructuredShock(Output):
    shock_class: Literal["customer_spend_cut", "key_person_departure", "unsupported"]
    target_name: str
    onset: Literal["sudden", "planned"]
    successor: Literal["insider", "outsider", "unnamed"] | None
    magnitude: float | None
    notes: list[str]


class Assignment(Output):
    agent_role: Literal["link_researcher", "analogue_researcher", "player_profiler"]
    slot_ids: list[str]
    guidance: str


class Plan(Output):
    assignments: list[Assignment]


class Lead(Output):
    slot_id: str
    url: str
    section_hint: str
    reason: str


class LeadBatch(Output):
    leads: list[Lead]


class FeatureTag(Output):
    key: str
    value: str


class ProposedEvent(Output):
    company: str
    yf_symbol: str
    event_date: date
    features: list[FeatureTag]
    source_url: str
    quote: str


class AnalogueBatch(Output):
    events: list[ProposedEvent]


class ProposedRow(Output):
    bucket: Literal["mild", "moderate", "severe"]
    probs: list[float]
    rationale: str
    precedent: str


class PolicyProposal(Output):
    rows: list[ProposedRow]


class ExtractedClaim(Output):
    slot_id: str
    quote: str
    value: float | None
    unit: Literal["fraction", "usd", "count", "text"]
    period: str | None
    subject: str
    object: str | None


class ExtractedClaims(Output):
    claims: list[ExtractedClaim]
