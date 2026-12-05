from dataclasses import dataclass
from typing import Literal

from ripple_contracts.enums import EdgeType, ShockClass
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.windows import Window

type SignRule = Literal["same", "from_input"]
type SizeRule = Literal["unsized", "relative"]


@dataclass(frozen=True)
class LinkKind:
    id: EdgeType
    kappa: str
    sign: SignRule


@dataclass(frozen=True)
class Windows:
    reaction: Window
    drift: Window


@dataclass(frozen=True)
class FollowHub:
    pass


@dataclass(frozen=True)
class OwnDraws:
    windows: Windows


type SectorRule = FollowHub | OwnDraws


@dataclass(frozen=True)
class Lift:
    pass


@dataclass(frozen=True)
class RivalBonus:
    through: EdgeType


type Counter = Lift | RivalBonus


@dataclass(frozen=True)
class PlayerRule:
    buys_through: EdgeType
    into_origin: bool
    counter: Counter


@dataclass(frozen=True)
class Template:
    hub: Windows
    severity: Window
    size: SizeRule
    sector: SectorRule
    demand_through: tuple[EdgeType, ...]
    player: PlayerRule


@dataclass(frozen=True)
class Registry:
    link_kinds: tuple[LinkKind, ...]
    templates: dict[ShockClass, Template]
    hops: int

    def link_kind(self, kind: EdgeType) -> LinkKind:
        for found in self.link_kinds:
            if found.id == kind:
                return found
        raise InvalidSpecError(f"the registry has no link kind {kind}")

    def template(self, shock_class: ShockClass) -> Template:
        found = self.templates.get(shock_class)
        if found is None:
            raise InvalidSpecError(f"the registry has no template for {shock_class}")
        return found


FIRM = Windows(reaction=Window.FIRM_REACTION, drift=Window.FIRM_DRIFT)
SECTOR = Windows(reaction=Window.SECTOR_REACTION, drift=Window.SECTOR_DRIFT)

LEGACY = Registry(
    link_kinds=(
        LinkKind(id=EdgeType.SUPPLIER, kappa="kappa_supplier", sign="same"),
        LinkKind(id=EdgeType.CUSTOMER, kappa="kappa_customer", sign="same"),
        LinkKind(id=EdgeType.RIVAL, kappa="kappa_rival", sign="from_input"),
    ),
    templates={
        ShockClass.KEY_PERSON_DEPARTURE: Template(
            hub=FIRM,
            severity=Window.FIRM_REACTION,
            size="unsized",
            sector=FollowHub(),
            demand_through=(),
            player=PlayerRule(
                buys_through=EdgeType.SUPPLIER,
                into_origin=True,
                counter=RivalBonus(through=EdgeType.RIVAL),
            ),
        ),
        ShockClass.CUSTOMER_SPEND_CUT: Template(
            hub=FIRM,
            severity=Window.SECTOR_REACTION,
            size="relative",
            sector=OwnDraws(windows=SECTOR),
            demand_through=(EdgeType.SUPPLIER,),
            player=PlayerRule(buys_through=EdgeType.SUPPLIER, into_origin=False, counter=Lift()),
        ),
    },
    hops=3,
)
