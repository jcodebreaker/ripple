import numpy as np
import pytest
from pydantic import TypeAdapter, ValidationError
from scipy import stats

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Beta,
    BetaParams,
    Dist,
    LogNormal,
    LogNormalParams,
    Normal,
    NormalParams,
    Point,
    PointParams,
    StudentT,
    StudentTParams,
)
from ripple_contracts.enums import DistKind
from ripple_engine.params import dists

U = np.linspace(0.001, 0.999, 401)


def test_beta_ppf_matches_scipy() -> None:
    got = dists.ppf(Beta(kind=DistKind.BETA, params=BetaParams(mean=0.12, n_eff=53.3)), U)
    expected = stats.beta.ppf(U, 0.12 * 53.3, 0.88 * 53.3)
    assert np.max(np.abs(got - expected)) < 1e-4


def test_beta_ppf_handles_degenerate_means() -> None:
    z = np.zeros(3)
    assert np.all(dists.beta_ppf(0.0, 10.0, z) == 0.0)
    assert np.all(dists.beta_ppf(1.0, 10.0, z) == 1.0)


@pytest.mark.parametrize(
    ("dist", "reference"),
    [
        (
            Normal(kind=DistKind.NORMAL, params=NormalParams(mu=1.0, sigma=2.0)),
            stats.norm(1.0, 2.0),
        ),
        (
            LogNormal(kind=DistKind.LOGNORMAL, params=LogNormalParams(median=1.5, sigma=0.5)),
            stats.lognorm(0.5, scale=1.5),
        ),
        (
            StudentT(kind=DistKind.STUDENT_T, params=StudentTParams(mu=-1.0, sigma=0.5, df=3.0)),
            stats.t(3.0, -1.0, 0.5),
        ),
    ],
)
def test_continuous_ppf_and_mean(dist: Dist, reference: stats.rv_continuous) -> None:
    assert np.allclose(dists.ppf(dist, U), reference.ppf(U))
    assert dists.mean(dist) == pytest.approx(float(reference.mean()))


def test_point_and_bernoulli() -> None:
    assert np.all(dists.ppf(Point(kind=DistKind.POINT, params=PointParams(value=0.2)), U) == 0.2)
    flips = dists.ppf(Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.3)), U)
    assert set(np.unique(flips)) <= {0.0, 1.0}
    assert flips.mean() == pytest.approx(0.3, abs=0.01)
    assert dists.mean(Beta(kind=DistKind.BETA, params=BetaParams(mean=0.4, n_eff=2.0))) == 0.4
    assert dists.mean(Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.3))) == 0.3


def test_missing_parameters_are_rejected() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Dist).validate_python({"kind": "beta", "params": {"mean": 0.4}})


def test_truncated_normal() -> None:
    draws = dists.truncated_normal_ppf(0.3, 0.4, U)
    assert draws.min() >= 0.0
    reference = stats.truncnorm(-0.3 / 0.4, np.inf, 0.3, 0.4)
    assert np.allclose(draws, reference.ppf(U), atol=1e-8)
    assert dists.truncated_normal_mean(0.3, 0.4) == pytest.approx(float(reference.mean()))
    assert np.all(dists.truncated_normal_ppf(-1.0, 0.0, U) == 0.0)
    assert dists.truncated_normal_mean(0.5, 0.0) == 0.5
    assert dists.truncated_normal_mean(-60.0, 1.0) == 0.0
