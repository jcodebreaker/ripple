from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ripple_contracts.enums import DistKind


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PointParams(_Frozen):
    value: float


class BetaParams(_Frozen):
    mean: float
    n_eff: float


class BernoulliParams(_Frozen):
    p: float


class NormalParams(_Frozen):
    mu: float
    sigma: float


class LogNormalParams(_Frozen):
    median: float
    sigma: float


class StudentTParams(_Frozen):
    mu: float
    sigma: float
    df: float


class Point(_Frozen):
    kind: Literal[DistKind.POINT]
    params: PointParams


class Beta(_Frozen):
    kind: Literal[DistKind.BETA]
    params: BetaParams


class Bernoulli(_Frozen):
    kind: Literal[DistKind.BERNOULLI]
    params: BernoulliParams


class Normal(_Frozen):
    kind: Literal[DistKind.NORMAL]
    params: NormalParams


class LogNormal(_Frozen):
    kind: Literal[DistKind.LOGNORMAL]
    params: LogNormalParams


class StudentT(_Frozen):
    kind: Literal[DistKind.STUDENT_T]
    params: StudentTParams


Dist = Annotated[
    Point | Beta | Bernoulli | Normal | LogNormal | StudentT, Field(discriminator="kind")
]
