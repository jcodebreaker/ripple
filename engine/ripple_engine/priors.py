import math
from collections.abc import Iterable

from ripple_contracts.enums import DistKind, ParamSource
from ripple_contracts.models import PIPELINE_VERSION, Dist, ModelParam
from ripple_engine.errors import InvalidSpecError

POOLED_PHI = "phi_theme_pooled"
PHI_PREFIX = "phi_theme:"
THEME_VOL = "theme_vol_daily"

type PriorRow = tuple[str, DistKind, dict[str, float], str]

PRIOR_ROWS: tuple[PriorRow, ...] = (
    (
        "kappa_supplier",
        DistKind.NORMAL,
        {"mu": 0.8, "sigma": 0.5},
        "Pass-through of a move to a supplier per unit of exposure to the power alpha.",
    ),
    (
        "kappa_customer",
        DistKind.NORMAL,
        {"mu": 0.4, "sigma": 0.4},
        "Pass-through of a move to a customer per unit of exposure to the power alpha.",
    ),
    (
        "kappa_rival",
        DistKind.NORMAL,
        {"mu": 0.3, "sigma": 0.4},
        "Pass-through of a move to a rival; its direction comes from the sign slot.",
    ),
    (
        POOLED_PHI,
        DistKind.NORMAL,
        {"mu": 0.3, "sigma": 0.2},
        "Theme move per unit of hub move, pooled across hubs.",
    ),
    ("exposure_alpha", DistKind.POINT, {"value": 0.5}, "Concavity of h(e) = e^alpha."),
    ("delta_hop", DistKind.NORMAL, {"mu": 0.5, "sigma": 0.1}, "Decay per extra hop."),
    (
        "kappa_rev",
        DistKind.LOGNORMAL,
        {"median": 1.5, "sigma": 0.5},
        "Share-price change per unit of revenue change.",
    ),
    (
        "class_return_multiplier:key_person_departure",
        DistKind.POINT,
        {"value": 0.5},
        "Key-person shocks pass mostly through the theme, half through the graph.",
    ),
    (
        "class_return_multiplier:customer_spend_cut",
        DistKind.POINT,
        {"value": 0.0},
        "A buyer's own share-price reaction is not what hits its suppliers.",
    ),
    ("m_ref", DistKind.POINT, {"value": 0.2}, "Reference cut size for scaling."),
    ("kernel_gamma", DistKind.POINT, {"value": 1.0}, "Analogue kernel bandwidth."),
    ("shrink_kappa0", DistKind.POINT, {"value": 5.0}, "Prior weight of the class mean."),
    (
        "tau_immediate_h",
        DistKind.LOGNORMAL,
        {"median": 0.75, "sigma": 0.3},
        "Arrival time scale in hours for immediate names.",
    ),
    ("k_immediate", DistKind.POINT, {"value": 1.0}, "Arrival shape for immediate names."),
    (
        "tau_next_session_h",
        DistKind.LOGNORMAL,
        {"median": 1.5, "sigma": 0.3},
        "Arrival time scale in hours for names that trade in the next session.",
    ),
    ("k_next_session", DistKind.POINT, {"value": 1.0}, "Arrival shape for next-session names."),
    (
        "tau_drift_h",
        DistKind.LOGNORMAL,
        {"median": 72.0, "sigma": 0.3},
        "Arrival time scale in hours for drifting names and for player responses.",
    ),
    ("k_drift", DistKind.POINT, {"value": 1.2}, "Arrival shape for drifting names."),
    ("lambda_policy", DistKind.POINT, {"value": 0.5}, "Weight of a researched policy."),
    ("action_trim_cut", DistKind.POINT, {"value": 0.10}, "Order cut of the trim action."),
    (
        "action_counter_raise",
        DistKind.POINT,
        {"value": 0.05},
        "Spend raise of the counter action under a spending cut.",
    ),
    ("recalibration", DistKind.POINT, {"value": 1.0}, "Noise multiplier; fitted in Phase 2."),
)


def prior_params() -> list[ModelParam]:
    return [
        ModelParam(
            name=name,
            dist=Dist(kind=kind, params=params),
            source=ParamSource.PRIOR,
            note=f"Assumed, not fitted. {note}",
            pipeline_version=PIPELINE_VERSION,
        )
        for name, kind, params, note in PRIOR_ROWS
    ]


def _normal(param: ModelParam) -> tuple[float, float] | None:
    if param.dist.kind != DistKind.NORMAL:
        return None
    return param.dist.params["mu"], param.dist.params["sigma"]


def shrink(fitted: ModelParam, prior: ModelParam) -> ModelParam:
    fit, base = _normal(fitted), _normal(prior)
    if fit is None or base is None or fit[1] <= 0.0 or base[1] <= 0.0:
        return fitted
    weight_fit, weight_prior = 1.0 / fit[1] ** 2, 1.0 / base[1] ** 2
    mu = (fit[0] * weight_fit + base[0] * weight_prior) / (weight_fit + weight_prior)
    sigma = math.sqrt(1.0 / (weight_fit + weight_prior))
    return fitted.model_copy(
        update={
            "dist": Dist(kind=DistKind.NORMAL, params={"mu": mu, "sigma": sigma}),
            "note": f"{fitted.note} Shrunk toward its prior.".strip(),
        }
    )


def _shrink_target(name: str, merged: dict[str, ModelParam]) -> ModelParam | None:
    if name.startswith(PHI_PREFIX):
        return merged.get(POOLED_PHI)
    return merged.get(name)


def _apply(merged: dict[str, ModelParam], param: ModelParam) -> None:
    target = _shrink_target(param.name, merged)
    if param.source == ParamSource.FITTED and target is not None:
        merged[param.name] = shrink(param, target)
    else:
        merged[param.name] = param


def overlay(priors: Iterable[ModelParam], kb_params: Iterable[ModelParam]) -> list[ModelParam]:
    merged = {p.name: p for p in priors}
    ordered = sorted(kb_params, key=lambda p: (p.name.startswith(PHI_PREFIX), p.name))
    for param in ordered:
        _apply(merged, param)
    return [merged[k] for k in sorted(merged)]


def theme_vol_param(value: float, known: Iterable[ModelParam]) -> ModelParam:
    existing = next((p for p in known if p.name == THEME_VOL), None)
    return ModelParam(
        name=THEME_VOL,
        dist=Dist(kind=DistKind.POINT, params={"value": value}),
        source=ParamSource.FITTED,
        n_obs=0 if existing is None else existing.n_obs,
        note="Daily volatility of the semiconductor theme factor, from prices.",
        pipeline_version=PIPELINE_VERSION,
    )


def required_names() -> frozenset[str]:
    return frozenset(row[0] for row in PRIOR_ROWS)


def param_table(params: Iterable[ModelParam]) -> dict[str, ModelParam]:
    table = {p.name: p for p in params}
    missing = sorted(required_names() - table.keys())
    if missing:
        raise InvalidSpecError(f"the spec is missing parameters: {', '.join(missing)}")
    return table
