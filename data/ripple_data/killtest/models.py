from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]
type BoolArray = npt.NDArray[np.bool_]

ALPHA = 0.5
DELTA = 0.5
HOPS = 3
SHRINK_DAYS = 5.0
EDGE_TYPES = ("supplier", "customer", "rival")


@dataclass(frozen=True)
class HubDay:
    hub: str
    day: date
    score: float
    ar_hub: float
    theta: float
    earnings: bool = False


@dataclass(frozen=True)
class DayObs:
    hub_day: HubDay
    names: tuple[str, ...]
    y: FloatArray
    beta_theme: FloatArray
    theta_target: FloatArray
    asian: BoolArray
    hub_name: BoolArray

    def subset(self, keep: BoolArray) -> "DayObs":
        return replace(
            self,
            names=tuple(n for n, k in zip(self.names, keep, strict=True) if k),
            y=self.y[keep],
            beta_theme=self.beta_theme[keep],
            theta_target=self.theta_target[keep],
            asian=self.asian[keep],
            hub_name=self.hub_name[keep],
        )


@dataclass(frozen=True)
class Options:
    alpha: float = ALPHA
    delta: float = DELTA
    hops: int = HOPS
    types: tuple[str, ...] = EDGE_TYPES
    theme: bool = True


@dataclass(frozen=True)
class Fit:
    kappa: dict[str, float]
    kappa_se: dict[str, float]
    kappa_n: dict[str, int]
    phi: dict[str, float]
    phi_se: dict[str, float]
    phi_n: dict[str, int]
    phi_pooled: float
    phi_pooled_se: float
    n_days: int = 0
    kappa_raw: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class DayScore:
    hub: str
    day: date
    score: float
    n_names: int
    rho: dict[str, float]
    ndcg: dict[str, float]
    hits: dict[str, int] = field(default_factory=dict)
    tries: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Placebo:
    gains: FloatArray

    def p_value(self, gain: float) -> float:
        return float((1 + np.count_nonzero(self.gains >= gain)) / (self.gains.size + 1))

    @property
    def mean(self) -> float:
        return float(np.mean(self.gains)) if self.gains.size else float("nan")

    @property
    def p95(self) -> float:
        return float(np.percentile(self.gains, 95)) if self.gains.size else float("nan")


@dataclass(frozen=True)
class Comparison:
    model: str
    verdict: str
    gain: float
    p_better: float
    interval: tuple[float, float]
    ndcg_model: float
    ndcg_b1: float
    placebo_mean: float
    placebo_p95: float
    p_placebo: float


@dataclass(frozen=True)
class Evaluation:
    days: list[DayScore]
    mean_rho: dict[str, float]
    mean_ndcg: dict[str, float]
    hit_rate: dict[str, float]
