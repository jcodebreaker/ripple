from typing import Annotated, Literal

from pydantic import Field

from ripple_contracts.enums import Stage
from ripple_contracts.models import Band, Model, QuantileSeries
from ripple_contracts.refs import EdgeIdText


class ThemeTerm(Model):
    source: Literal["theme"]
    value: float


class AnalogueTerm(Model):
    source: Literal["analogues"]
    value: float


class LinkTerm(Model):
    source: Literal["link"]
    value: float
    edge: EdgeIdText
    via_id: str


class PlayerTerm(Model):
    source: Literal["player"]
    value: float


Contribution = Annotated[
    ThemeTerm | AnalogueTerm | LinkTerm | PlayerTerm, Field(discriminator="source")
]


class NodeResult(Model):
    entity_id: str
    effect: QuantileSeries
    total: Band
    usual_range_80: list[float]
    sigma_units_final: float
    prob_down: float
    priced_in_conflict: bool
    contributions: list[Contribution]


class ActionGroup(Model):
    action_id: str
    probability: float
    node_p50_final: tuple[tuple[str, float], ...]


class PlayerOutcome(Model):
    player_id: str
    shares: tuple[tuple[str, float], ...]
    groups: list[ActionGroup]


class SimResult(Model):
    spec_hash: str
    engine_version: str
    stage: Stage
    n_runs: int
    seed: int
    few_analogues: bool
    nodes: list[NodeResult]
    player: PlayerOutcome | None


class FinalQuantiles(Model):
    p10: dict[str, float]
    p50: dict[str, float]
    p90: dict[str, float]


class Attribution(Model):
    base: FinalQuantiles
    whole: FinalQuantiles
    passes: dict[str, FinalQuantiles]
