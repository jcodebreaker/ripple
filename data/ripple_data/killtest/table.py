from dataclasses import dataclass

from ripple_contracts.enums import EdgeType
from ripple_data.errors import DataError
from ripple_data.killtest.models import Fit


@dataclass(frozen=True)
class ParamTable:
    kappa: dict[EdgeType, float]
    phi: dict[str, float]
    phi_pooled: float

    def phi_point(self, hub: str) -> float:
        return self.phi.get(hub, self.phi_pooled)


@dataclass(frozen=True)
class Estimate:
    point: float
    centre: float
    se: float
    n: int


@dataclass(frozen=True)
class FittedTable:
    kappa: dict[EdgeType, Estimate]
    phi: dict[str, Estimate]
    phi_pooled: Estimate
    n_days: int


def param_table(fit: Fit) -> ParamTable:
    kappa = {EdgeType(kind): value for kind, value in fit.kappa.items()}
    return ParamTable(kappa=kappa, phi=dict(fit.phi), phi_pooled=fit.phi_pooled)


def _missing(fit: Fit) -> list[str]:
    kappa_stats = fit.kappa_se.keys() & fit.kappa_n.keys() & fit.kappa_raw.keys()
    phi_stats = fit.phi_se.keys() & fit.phi_n.keys()
    found = [f"kappa {k}" for k in fit.kappa if k not in kappa_stats]
    return found + [f"phi {h}" for h in fit.phi if h not in phi_stats]


def fitted_table(fit: Fit) -> FittedTable:
    missing = _missing(fit)
    if missing or fit.n_days < 1:
        raise DataError(f"a full fit needs its statistics; missing {missing}, {fit.n_days} days")
    return FittedTable(
        kappa={
            EdgeType(k): Estimate(v, fit.kappa_raw[k], fit.kappa_se[k], fit.kappa_n[k])
            for k, v in fit.kappa.items()
        },
        phi={h: Estimate(v, v, fit.phi_se[h], fit.phi_n[h]) for h, v in fit.phi.items()},
        phi_pooled=Estimate(fit.phi_pooled, fit.phi_pooled, fit.phi_pooled_se, fit.n_days),
        n_days=fit.n_days,
    )
