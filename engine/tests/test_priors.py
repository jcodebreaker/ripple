import math

import pytest

from ripple_contracts.dists import Normal, NormalParams, Point, PointParams
from ripple_contracts.enums import DistKind, ParamSource, ShockClass
from ripple_contracts.models import PIPELINE_VERSION, ModelParam
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.priors import (
    POOLED_PHI,
    overlay,
    prior_params,
    shrink,
)
from ripple_engine.params.registry import SHIPPED_REGISTRY
from ripple_engine.params.resolve import resolve
from ripple_testing import make_shock


def fitted(name: str, mu: float, sigma: float) -> ModelParam:
    return ModelParam(
        name=name,
        dist=Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mu, sigma=sigma)),
        source=ParamSource.FITTED,
        n_obs=20,
        note="Fitted.",
        pipeline_version=PIPELINE_VERSION,
    )


def test_shrink_is_precision_weighted() -> None:
    prior = next(p for p in prior_params() if p.name == "kappa_supplier")
    post = shrink(fitted("kappa_supplier", 0.4, 0.25), prior)
    w_fit, w_prior = 1 / 0.25**2, 1 / 0.5**2
    assert isinstance(post.dist, Normal)
    assert post.dist.params.mu == pytest.approx((0.4 * w_fit + 0.8 * w_prior) / (w_fit + w_prior))
    assert post.dist.params.sigma == pytest.approx(math.sqrt(1 / (w_fit + w_prior)))
    assert post.source == ParamSource.FITTED
    exact = fitted("kappa_supplier", 0.4, 0.0)
    assert shrink(exact, prior) == exact
    pointed = exact.model_copy(
        update={"dist": Point(kind=DistKind.POINT, params=PointParams(value=1.0))}
    )
    assert shrink(pointed, prior) == pointed


def test_overlay_shrinks_hub_phi_toward_pooled_posterior() -> None:
    merged = {
        p.name: p
        for p in overlay(
            prior_params(), [fitted("phi_theme:nvda", 0.6, 0.1), fitted(POOLED_PHI, 0.3, 0.1)]
        )
    }
    pooled, hub = merged[POOLED_PHI].dist, merged["phi_theme:nvda"].dist
    assert isinstance(pooled, Normal)
    assert isinstance(hub, Normal)
    mu, sigma = pooled.params.mu, pooled.params.sigma
    assert mu == pytest.approx(0.3)
    expected = (0.6 / 0.01 + mu / sigma**2) / (1 / 0.01 + 1 / sigma**2)
    assert hub.params.mu == pytest.approx(expected)
    replacement = fitted("m_ref", 0.3, 0.1).model_copy(update={"source": ParamSource.PRIOR})
    replaced = {
        p.name: p for p in overlay(prior_params(), [replacement, fitted("other", 1.0, 1.0)])
    }
    assert replaced["m_ref"] == replacement
    assert "other" in replaced
    assert list(replaced) == sorted(replaced)


@pytest.mark.parametrize("shock_class", list(ShockClass))
def test_priors_cover_every_parameter_the_engine_reads(shock_class: ShockClass) -> None:
    shock = make_shock(shock_class, target_id="nvda")
    found = resolve(
        [*prior_params(), fitted("phi_theme:nvda", 0.4, 0.1)],
        shock,
        SHIPPED_REGISTRY.for_shock(shock.shock_class),
    )
    assert found.kernels.reaction.phi.dist == Normal(
        kind=DistKind.NORMAL, params=NormalParams(mu=0.4, sigma=0.1)
    )
    assert found.kernels.network.multiplier.name == f"class_return_multiplier:{shock_class}"
    assert (
        resolve(
            prior_params(), shock, SHIPPED_REGISTRY.for_shock(shock.shock_class)
        ).kernels.reaction.phi.name
        == POOLED_PHI
    )
    partial = [p for p in prior_params() if p.name != "delta_hop"]
    with pytest.raises(InvalidSpecError, match="delta_hop"):
        resolve(partial, shock, SHIPPED_REGISTRY.for_shock(shock.shock_class))
