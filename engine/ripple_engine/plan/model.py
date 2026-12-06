from dataclasses import dataclass

from ripple_contracts.dists import Dist, Point, PointParams
from ripple_contracts.enums import DistKind
from ripple_contracts.models import Edge, ScenarioSpec, Slot
from ripple_contracts.refs import MAGNITUDE, PRICED_IN, EdgeSlot, SlotRef, parse_slot_ref
from ripple_contracts.registry import LinkKind, Template
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.actions import PlayerConfig, player_config
from ripple_engine.kernels.hub_reaction import ReactionStats, reaction_stats
from ripple_engine.kernels.layout import Layout, build_layout
from ripple_engine.params.registry import link_kind
from ripple_engine.params.resolve import Kernels, Param, calibration_means, resolve


@dataclass(frozen=True)
class Model:
    spec: ScenarioSpec
    layout: Layout
    params: Kernels[Param]
    reaction: ReactionStats
    slots: dict[str, Slot]
    refs: dict[str, SlotRef]
    exposure: tuple[Dist, ...]
    exists: tuple[Dist, ...]
    sign: tuple[Dist | None, ...]
    priced_in: Dist
    magnitude: Dist
    player: PlayerConfig | None
    template: Template
    link_kinds: tuple[LinkKind, ...]
    hops: int


def slot_ref(slot_id: str) -> SlotRef:
    ref = parse_slot_ref(slot_id)
    if ref is None:
        raise InvalidSpecError(f"{slot_id!r} is not a slot id")
    return ref


def _slot_dist(slots: dict[str, Slot], slot_id: str) -> Dist:
    slot = slots.get(slot_id)
    if slot is None or slot.dist is None:
        raise InvalidSpecError(f"the spec has no distribution for slot {slot_id}")
    return slot.dist


def _sign(slots: dict[str, Slot], edge: Edge, kinds: tuple[LinkKind, ...]) -> Dist | None:
    if link_kind(kinds, edge.type).sign == "same":
        return None
    return _slot_dist(slots, str(EdgeSlot(edge.ref, "sign")))


def _magnitude(spec: ScenarioSpec, slots: dict[str, Slot], template: Template) -> Dist:
    if str(MAGNITUDE) in slots:
        return _slot_dist(slots, str(MAGNITUDE))
    if spec.shock.magnitude is not None:
        return Point(kind=DistKind.POINT, params=PointParams(value=spec.shock.magnitude))
    if template.size == "relative":
        raise InvalidSpecError("a relative-size template needs a magnitude")
    return Point(kind=DistKind.POINT, params=PointParams(value=0.0))


def compile_model(spec: ScenarioSpec) -> Model:
    if not spec.grid:
        raise InvalidSpecError("the spec has no time grid")
    registry = spec.registry
    if registry.template.id != spec.shock.shock_class:
        raise InvalidSpecError(f"the spec's template is not for {spec.shock.shock_class}")
    layout = build_layout(spec)
    parameters = resolve(spec.params, spec.shock, registry)
    calibration = calibration_means(parameters)
    slots = {s.slot_id: s for s in spec.slots}
    template = registry.template
    return Model(
        spec=spec,
        layout=layout,
        params=parameters.kernels,
        reaction=reaction_stats(spec, calibration.kernel_gamma, calibration.shrink_kappa0),
        slots=slots,
        refs={s.slot_id: slot_ref(s.slot_id) for s in spec.slots},
        exposure=tuple(_slot_dist(slots, str(EdgeSlot(e.ref, "exposure"))) for e in layout.edges),
        exists=tuple(_slot_dist(slots, str(EdgeSlot(e.ref, "exists"))) for e in layout.edges),
        sign=tuple(_sign(slots, e, registry.link_kinds) for e in layout.edges),
        priced_in=_slot_dist(slots, str(PRICED_IN)),
        magnitude=_magnitude(spec, slots, template),
        player=player_config(spec, layout, slots, template.player),
        template=template,
        link_kinds=registry.link_kinds,
        hops=registry.hops,
    )
