from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.layout import LAG_ORDER
from ripple_engine.params.priors import POOLED_PHI
from ripple_engine.params.registry import LEGACY, FollowHub, OwnDraws, Registry, Template
from ripple_engine.params.resolve import Kernels, parameter_names


def _sector_inputs(template: Template, kernels: Kernels[str]) -> tuple[str, ...]:
    reaction = kernels.reaction
    match template.sector:
        case FollowHub():
            return POOLED_PHI, reaction.phi
        case OwnDraws():
            names = [reaction.m_ref]
            if reaction.theme_vol is not None:
                names.append(reaction.theme_vol)
            if reaction.phi != POOLED_PHI:
                names.append(reaction.phi)
            return tuple(names)


def _lag(spec: ScenarioSpec, entity_id: str) -> int:
    for node in spec.nodes:
        if node.entity.entity_id == entity_id:
            return LAG_ORDER.index(node.lag_class)
    raise InvalidSpecError(f"no company {entity_id} in the spec")


def value_params(
    spec: ScenarioSpec, entity_id: str, with_noise: bool, registry: Registry = LEGACY
) -> tuple[str, ...]:
    found = parameter_names(spec.params, spec.shock, registry.link_kinds)
    kernels, calibration = found.kernels, found.calibration
    network, timing, responses = kernels.network, kernels.timing, kernels.responses
    lag = _lag(spec, entity_id)
    template = registry.template(spec.shock.shock_class)
    names = {calibration.kernel_gamma, calibration.shrink_kappa0, calibration.lambda_policy}
    names.update(_sector_inputs(template, kernels))
    names.update(network.kappas.values())
    names.update((network.alpha, network.delta_hop, network.kappa_rev))
    names.update((timing.tau[lag], timing.shape[lag]))
    names.update((responses.trim_cut, responses.counter_raise))
    if with_noise:
        names.add(kernels.recalibration)
    present = {p.name for p in spec.params}
    return tuple(n for n in sorted(names) if n in present)
