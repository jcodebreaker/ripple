from typing import Literal

from ripple_contracts.enums import Stage
from ripple_contracts.models import Band, Model, QuantileSeries

type ContributionSource = Literal["theme", "analogues", "link", "player"]


class Contribution(Model):
    source: ContributionSource
    value: float
    edge_id: str | None = None
    via_id: str | None = None


class NodeResult(Model):
    entity_id: str
    effect: QuantileSeries
    total: Band
    median_final: float
    usual_range_80: list[float]
    sigma_units_final: float
    prob_down: float
    priced_in_conflict: bool
    contributions: list[Contribution]


class ActionGroup(Model):
    action_id: str
    probability: float
    node_p50_final: dict[str, float]


class PlayerOutcome(Model):
    player_id: str
    shares: dict[str, float]
    groups: list[ActionGroup]


class SimResult(Model):
    spec_hash: str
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
