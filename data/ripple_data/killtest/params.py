import math

from ripple_contracts.dists import Normal, NormalParams
from ripple_contracts.enums import DistKind, ParamSource
from ripple_contracts.models import PIPELINE_VERSION, ModelParam
from ripple_data.killtest.models import EDGE_TYPES, Fit


def _normal(name: str, mu: float, sigma: float, n_obs: int, note: str) -> ModelParam | None:
    if not (math.isfinite(mu) and math.isfinite(sigma) and sigma > 0):
        return None
    return ModelParam(
        name=name,
        dist=Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mu, sigma=sigma)),
        source=ParamSource.FITTED,
        n_obs=n_obs,
        note=note,
        pipeline_version=PIPELINE_VERSION,
    )


def fitted_params(fit: Fit, n_days: int) -> list[ModelParam]:
    found: list[ModelParam | None] = []
    for edge_type in EDGE_TYPES:
        found.append(
            _normal(
                f"kappa_{edge_type}",
                fit.kappa_raw.get(edge_type, fit.kappa[edge_type]),
                fit.kappa_se[edge_type],
                fit.kappa_n[edge_type],
                f"Kill test fit on the {n_days} development hub-move days: pooled least squares "
                "through the origin of the theme-residual move on first-hop features. mu is the "
                "unclipped estimate and sigma its standard error clustered by day; the engine "
                "draws every kappa_* from this normal truncated at 0, so no draw is negative and "
                f"the kill test's point value is the clip, {fit.kappa[edge_type]:.4f}.",
            )
        )
    for hub, value in sorted(fit.phi.items()):
        found.append(
            _normal(
                f"phi_theme:{hub}",
                value,
                fit.phi_se[hub],
                fit.phi_n[hub],
                f"Theme move per unit of {hub} move on its hub-move days, shrunk to the pooled "
                "slope with a prior weight of 5 days; sigma is the standard error of the shrunk "
                "estimate (own and pooled slopes combined, their covariance taken as the pooled "
                "variance).",
            )
        )
    found.append(
        _normal(
            "phi_theme_pooled",
            fit.phi_pooled,
            fit.phi_pooled_se,
            n_days,
            f"Theme move per unit of hub move, pooled over {n_days} hub-move days.",
        )
    )
    return [p for p in found if p is not None]
