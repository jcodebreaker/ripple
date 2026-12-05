from dataclasses import dataclass

from ripple_contracts.enums import DistKind, EdgeType, ShockClass
from ripple_contracts.models import Dist, ModelParam, ScenarioSpec, Slot
from ripple_engine import dists
from ripple_engine.actions import PlayerConfig, player_config
from ripple_engine.base_reaction import ReactionStats, reaction_stats
from ripple_engine.errors import InvalidSpecError
from ripple_engine.ids import MAGNITUDE, PRICED_IN, exists_slot, exposure_slot, sign_slot
from ripple_engine.layout import Layout, build_layout
from ripple_engine.priors import POOLED_PHI, param_table


@dataclass(frozen=True)
class Model:
    spec: ScenarioSpec
    layout: Layout
    params: dict[str, ModelParam]
    reaction: ReactionStats
    slots: dict[str, Slot]
    exposure: tuple[Dist, ...]
    exists: tuple[Dist, ...]
    sign: tuple[Dist | None, ...]
    priced_in: Dist
    magnitude: Dist
    player: PlayerConfig | None

    @property
    def shock_class(self) -> ShockClass:
        return self.spec.shock.shock_class

    @property
    def phi_name(self) -> str:
        name = f"phi_theme:{self.spec.shock.target_id}"
        return name if name in self.params else POOLED_PHI

    def param_mean(self, name: str) -> float:
        return dists.mean(self.param(name).dist)

    def param(self, name: str) -> ModelParam:
        if name not in self.params:
            raise InvalidSpecError(f"the spec has no parameter {name}")
        return self.params[name]


def _slot_dist(slots: dict[str, Slot], slot_id: str) -> Dist:
    slot = slots.get(slot_id)
    if slot is None or slot.dist is None:
        raise InvalidSpecError(f"the spec has no distribution for slot {slot_id}")
    dists.check(slot.dist)
    return slot.dist


def _sign(slots: dict[str, Slot], edge_id: str, edge_type: EdgeType) -> Dist | None:
    if edge_type != EdgeType.RIVAL:
        return None
    return _slot_dist(slots, sign_slot(edge_id))


def _magnitude(spec: ScenarioSpec, slots: dict[str, Slot]) -> Dist:
    if MAGNITUDE in slots:
        return _slot_dist(slots, MAGNITUDE)
    if spec.shock.magnitude is not None:
        return Dist(kind=DistKind.POINT, params={"value": spec.shock.magnitude})
    if spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT:
        raise InvalidSpecError("a spending cut needs a magnitude")
    return Dist(kind=DistKind.POINT, params={"value": 0.0})


def compile_model(spec: ScenarioSpec) -> Model:
    if not spec.grid:
        raise InvalidSpecError("the spec has no time grid")
    layout = build_layout(spec)
    params = param_table(spec.params)
    slots = {s.slot_id: s for s in spec.slots}
    gamma = dists.mean(params["kernel_gamma"].dist)
    kappa0 = dists.mean(params["shrink_kappa0"].dist)
    return Model(
        spec=spec,
        layout=layout,
        params=params,
        reaction=reaction_stats(spec, gamma, kappa0),
        slots=slots,
        exposure=tuple(_slot_dist(slots, exposure_slot(e.edge_id)) for e in layout.edges),
        exists=tuple(_slot_dist(slots, exists_slot(e.edge_id)) for e in layout.edges),
        sign=tuple(_sign(slots, e.edge_id, e.type) for e in layout.edges),
        priced_in=_slot_dist(slots, PRICED_IN),
        magnitude=_magnitude(spec, slots),
        player=player_config(spec, layout, slots),
    )
