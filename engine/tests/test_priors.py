import math

import pytest

from ripple_contracts.dists import Normal, NormalParams, Point, PointParams
from ripple_contracts.enums import DistKind, ParamSource, ShockClass
from ripple_contracts.models import PIPELINE_VERSION, ModelParam
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.priors import (
    POOLED_PHI,
    THEME_VOL,
    overlay,
    prior_params,
    shrink,
    theme_vol_param,
)
from ripple_engine.params.registry import LEGACY
from ripple_engine.params.resolve import resolve
from ripple_testing import make_shock

SPEC_PRIORS = {
    "kappa_supplier",
    "kappa_customer",
    "kappa_rival",
    POOLED_PHI,
    "exposure_alpha",
    "delta_hop",
    "kappa_rev",
    "class_return_multiplier:key_person_departure",
    "class_return_multiplier:customer_spend_cut",
    "m_ref",
    "kernel_gamma",
    "shrink_kappa0",
    "tau_immediate_h",
    "k_immediate",
    "tau_next_session_h",
    "k_next_session",
    "tau_drift_h",
    "k_drift",
    "lambda_policy",
    "action_trim_cut",
    "action_counter_raise",
    "recalibration",
}


def fitted(name: str, mu: float, sigma: float) -> ModelParam:
    return ModelParam(
        name=name,
        dist=Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mu, sigma=sigma)),
        source=ParamSource.FITTED,
        n_obs=20,
        note="Fitted.",
        pipeline_version=PIPELINE_VERSION,
    )


def test_prior_table_covers_every_spec_prior() -> None:
    params = prior_params()
    assert {p.name for p in params} == SPEC_PRIORS
    assert all(p.source == ParamSource.PRIOR for p in params)
    assert all(p.note.startswith("Assumed, not fitted.") for p in params)


def test_shrink_is_precision_weighted() -> None:
    prior = next(p for p in prior_params() if p.name == "kappa_supplier")
    post = shrink(fitted("kappa_supplier", 0.4, 0.25), prior)
    w_fit, w_prior = 1 / 0.25**2, 1 / 0.5**2
    assert isinstance(post.dist, Normal)
    assert post.dist.params.mu == pytest.approx((0.4 * w_fit + 0.8 * w_prior) / (w_fit + w_prior))
    assert post.dist.params.sigma == pytest.approx(math.sqrt(1 / (w_fit + w_prior)))
    assert post.source == ParamSource.FITTED


def test_shrink_keeps_non_normal_or_degenerate_fits() -> None:
    prior = next(p for p in prior_params() if p.name == "kappa_supplier")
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


def test_overlay_replaces_priors_and_keeps_unknown_names() -> None:
    replacement = fitted("m_ref", 0.3, 0.1).model_copy(update={"source": ParamSource.PRIOR})
    merged = {p.name: p for p in overlay(prior_params(), [replacement, fitted("other", 1.0, 1.0)])}
    assert merged["m_ref"] == replacement
    assert merged["other"].dist == Normal(
        kind=DistKind.NORMAL, params=NormalParams(mu=1.0, sigma=1.0)
    )
    assert list(merged) == sorted(merged)


def test_theme_vol_param_keeps_observation_count() -> None:
    known = [fitted(THEME_VOL, 0.02, 0.0).model_copy(update={"n_obs": 250})]
    param = theme_vol_param(0.019, known)
    assert param.dist == Point(kind=DistKind.POINT, params=PointParams(value=0.019))
    assert param.n_obs == 250
    assert theme_vol_param(0.02, []).n_obs == 0


@pytest.mark.parametrize("shock_class", list(ShockClass))
def test_priors_cover_every_parameter_the_engine_reads(shock_class: ShockClass) -> None:
    shock = make_shock(shock_class, target_id="nvda")
    found = resolve([*prior_params(), fitted("phi_theme:nvda", 0.4, 0.1)], shock, LEGACY.link_kinds)
    assert found.kernels.reaction.phi.dist == Normal(
        kind=DistKind.NORMAL, params=NormalParams(mu=0.4, sigma=0.1)
    )
    assert found.kernels.network.multiplier.name == f"class_return_multiplier:{shock_class}"
    assert resolve(prior_params(), shock, LEGACY.link_kinds).kernels.reaction.phi.name == POOLED_PHI
    partial = [p for p in prior_params() if p.name != "delta_hop"]
    with pytest.raises(InvalidSpecError, match="delta_hop"):
        resolve(partial, shock, LEGACY.link_kinds)
