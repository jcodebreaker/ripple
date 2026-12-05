from importlib import resources
from typing import Literal

from ripple_contracts.models import (
    Document,
    Edge,
    Entity,
    EventRecord,
    Evidence,
    MarketState,
    Model,
    ModelParam,
)


class StoredDocument(Model):
    document: Document
    text: str


class MiniKBData(Model):
    synthetic: Literal[True]
    description: str
    theme_vol_daily: float
    entities: list[Entity]
    market_states: list[MarketState]
    edges: list[Edge]
    documents: list[StoredDocument]
    evidence: list[Evidence]
    events: list[EventRecord]
    model_params: list[ModelParam]


def load_mini_kb() -> MiniKBData:
    text = resources.files("ripple_contracts.testing").joinpath("mini_kb.json").read_text("utf-8")
    return MiniKBData.model_validate_json(text)
