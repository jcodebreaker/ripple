from ripple_contracts.models import ScenarioSpec
from ripple_contracts.registry import FollowHub, OwnDraws, Template
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.layout import LAG_ORDER
from ripple_engine.params.priors import POOLED_PHI
from ripple_engine.params.registry import sector_rule
from ripple_engine.params.resolve import Kernels, resolve


def _sector_inputs(spec: ScenarioSpec, template: Template, kernels: Kernels[str]) -> set[str]:
    reaction = kernels.reaction
    match sector_rule(template):
        case FollowHub():
            pooled = {POOLED_PHI} & {p.name for p in spec.params}
            return {reaction.phi, *pooled}
        case OwnDraws():
            names = {reaction.m_ref}
            if reaction.theme_vol is not None:
                names.add(reaction.theme_vol)
            if reaction.phi != POOLED_PHI:
                names.add(reaction.phi)
            return names
        case None:
            return set()


def _lag(spec: ScenarioSpec, entity_id: str) -> int:
    for node in spec.nodes:
        if node.entity.entity_id == entity_id:
            return LAG_ORDER.index(node.lag_class)
    raise InvalidSpecError(f"no company {entity_id} in the spec")


def value_params(spec: ScenarioSpec, entity_id: str, with_noise: bool) -> tuple[str, ...]:
    resolved = resolve(spec.params, spec.shock, spec.registry)
    kernels = resolved.kernels.map(lambda p: p.name)
    calibration = resolved.calibration.map(lambda p: p.name)
    network, timing, responses = kernels.network, kernels.timing, kernels.responses
    lag = _lag(spec, entity_id)
    template = spec.registry.template
    names = {calibration.kernel_gamma, calibration.shrink_kappa0, calibration.lambda_policy}
    names.update(_sector_inputs(spec, template, kernels))
    names.update(network.kappas.values())
    names.update((network.alpha, network.delta_hop, network.kappa_rev))
    names.update((timing.tau[lag], timing.shape[lag]))
    names.update((responses.trim_cut, responses.counter_raise))
    if with_noise:
        names.add(kernels.recalibration)
    return tuple(sorted(names))
