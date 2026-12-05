from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from ripple_contracts.dists import Dist
from ripple_contracts.enums import EdgeType
from ripple_contracts.models import ModelParam, Shock
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params import dists
from ripple_engine.params.priors import PHI_PREFIX, POOLED_PHI, THEME_VOL
from ripple_engine.params.registry import LinkKind

DELTA_HOP_RANGE = (0.1, 0.9)


@dataclass(frozen=True)
class Param:
    name: str
    dist: Dist
    truncated: bool = False
    clip: tuple[float, float] | None = None


@dataclass(frozen=True)
class Network[T]:
    kappas: dict[EdgeType, T]
    alpha: T
    delta_hop: T
    kappa_rev: T
    multiplier: T

    def map[U](self, f: Callable[[T], U]) -> "Network[U]":
        return Network(
            kappas={kind: f(value) for kind, value in self.kappas.items()},
            alpha=f(self.alpha),
            delta_hop=f(self.delta_hop),
            kappa_rev=f(self.kappa_rev),
            multiplier=f(self.multiplier),
        )


@dataclass(frozen=True)
class Reaction[T]:
    m_ref: T
    phi: T
    theme_vol: T | None

    def map[U](self, f: Callable[[T], U]) -> "Reaction[U]":
        theme_vol = None if self.theme_vol is None else f(self.theme_vol)
        return Reaction(m_ref=f(self.m_ref), phi=f(self.phi), theme_vol=theme_vol)


@dataclass(frozen=True)
class Timing[T]:
    tau: tuple[T, T, T]
    shape: tuple[T, T, T]

    def map[U](self, f: Callable[[T], U]) -> "Timing[U]":
        tau, shape = self.tau, self.shape
        return Timing(
            tau=(f(tau[0]), f(tau[1]), f(tau[2])),
            shape=(f(shape[0]), f(shape[1]), f(shape[2])),
        )


@dataclass(frozen=True)
class Responses[T]:
    trim_cut: T
    counter_raise: T

    def map[U](self, f: Callable[[T], U]) -> "Responses[U]":
        return Responses(trim_cut=f(self.trim_cut), counter_raise=f(self.counter_raise))


@dataclass(frozen=True)
class Kernels[T]:
    network: Network[T]
    reaction: Reaction[T]
    timing: Timing[T]
    responses: Responses[T]
    recalibration: T

    def map[U](self, f: Callable[[T], U]) -> "Kernels[U]":
        return Kernels(
            network=self.network.map(f),
            reaction=self.reaction.map(f),
            timing=self.timing.map(f),
            responses=self.responses.map(f),
            recalibration=f(self.recalibration),
        )


@dataclass(frozen=True)
class Calibration[T]:
    kernel_gamma: T
    shrink_kappa0: T
    lambda_policy: T

    def map[U](self, f: Callable[[T], U]) -> "Calibration[U]":
        return Calibration(
            kernel_gamma=f(self.kernel_gamma),
            shrink_kappa0=f(self.shrink_kappa0),
            lambda_policy=f(self.lambda_policy),
        )


@dataclass(frozen=True)
class Parameters[T]:
    kernels: Kernels[T]
    calibration: Calibration[T]


class _Lookup[T](Protocol):
    def param(
        self, name: str, truncated: bool = False, clip: tuple[float, float] | None = None
    ) -> T: ...

    def has(self, name: str) -> bool: ...


@dataclass(frozen=True)
class _Names:
    present: frozenset[str]

    def param(
        self, name: str, truncated: bool = False, clip: tuple[float, float] | None = None
    ) -> str:
        return name

    def has(self, name: str) -> bool:
        return name in self.present


@dataclass(frozen=True)
class _Table:
    rows: dict[str, ModelParam]

    def has(self, name: str) -> bool:
        return name in self.rows

    def param(
        self, name: str, truncated: bool = False, clip: tuple[float, float] | None = None
    ) -> Param:
        found = self.rows.get(name)
        if found is None:
            raise InvalidSpecError(f"the spec is missing parameter {name}")
        return Param(name=name, dist=found.dist, truncated=truncated, clip=clip)


def _network[T](table: _Lookup[T], shock: Shock, link_kinds: tuple[LinkKind, ...]) -> Network[T]:
    return Network(
        kappas={k.id: table.param(k.kappa, truncated=True) for k in link_kinds},
        alpha=table.param("exposure_alpha"),
        delta_hop=table.param("delta_hop", clip=DELTA_HOP_RANGE),
        kappa_rev=table.param("kappa_rev"),
        multiplier=table.param(f"class_return_multiplier:{shock.shock_class}"),
    )


def _reaction[T](table: _Lookup[T], shock: Shock) -> Reaction[T]:
    hub_phi = f"{PHI_PREFIX}{shock.target_id}"
    return Reaction(
        m_ref=table.param("m_ref"),
        phi=table.param(hub_phi if table.has(hub_phi) else POOLED_PHI),
        theme_vol=table.param(THEME_VOL) if table.has(THEME_VOL) else None,
    )


def _kernels[T](table: _Lookup[T], shock: Shock, link_kinds: tuple[LinkKind, ...]) -> Kernels[T]:
    def named(*names: str) -> tuple[T, T, T]:
        first, second, third = (table.param(n) for n in names)
        return first, second, third

    return Kernels(
        network=_network(table, shock, link_kinds),
        reaction=_reaction(table, shock),
        timing=Timing(
            tau=named("tau_immediate_h", "tau_next_session_h", "tau_drift_h"),
            shape=named("k_immediate", "k_next_session", "k_drift"),
        ),
        responses=Responses(
            trim_cut=table.param("action_trim_cut"),
            counter_raise=table.param("action_counter_raise"),
        ),
        recalibration=table.param("recalibration"),
    )


def _parameters[T](
    table: _Lookup[T], shock: Shock, link_kinds: tuple[LinkKind, ...]
) -> Parameters[T]:
    return Parameters(
        kernels=_kernels(table, shock, link_kinds),
        calibration=Calibration(
            kernel_gamma=table.param("kernel_gamma"),
            shrink_kappa0=table.param("shrink_kappa0"),
            lambda_policy=table.param("lambda_policy"),
        ),
    )


def resolve(
    params: Iterable[ModelParam], shock: Shock, link_kinds: tuple[LinkKind, ...]
) -> Parameters[Param]:
    return _parameters(_Table({p.name: p for p in params}), shock, link_kinds)


def parameter_names(
    params: Iterable[ModelParam], shock: Shock, link_kinds: tuple[LinkKind, ...]
) -> Parameters[str]:
    return _parameters(_Names(frozenset(p.name for p in params)), shock, link_kinds)


def calibration_means(parameters: Parameters[Param]) -> Calibration[float]:
    return parameters.calibration.map(lambda p: dists.mean(p.dist))
