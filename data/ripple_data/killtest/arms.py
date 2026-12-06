from collections.abc import Sequence

import numpy as np

from ripple_contracts.enums import EdgeType
from ripple_contracts.models import Edge
from ripple_contracts.registry import LinkKind
from ripple_data.killtest.models import Options
from ripple_engine import Arm, Channel, Points, Registry

DIRECT_KAPPA = "kappa_supplier_direct"


def registry(types: tuple[str, ...], hops: int) -> Registry:
    kinds = tuple(LinkKind(id=EdgeType(t), kappa=f"kappa_{t}", sign="from_input") for t in types)
    return Registry(link_kinds=kinds, templates=(), hops=hops)


SECTOR_BETA = Arm(registry=Registry(link_kinds=(), templates=(), hops=1), channels=("sector",))
SUPPLIER_SHARE = Arm(
    registry=Registry(
        link_kinds=(LinkKind(id=EdgeType.SUPPLIER, kappa=DIRECT_KAPPA, sign="same"),),
        templates=(),
        hops=1,
    ),
    channels=("links",),
)


def propagation(options: Options) -> Arm:
    channels: tuple[Channel, ...] = ("sector", "links") if options.theme else ("links",)
    return Arm(registry=registry(options.types, options.hops), channels=channels)


def supplier_share_links(edges: Sequence[Edge]) -> tuple[Edge, ...]:
    return tuple(e.model_copy(update={"p_exists": 1.0}) for e in edges)


def supplier_share_points(options: Options) -> Points:
    return Points(kappas={DIRECT_KAPPA: np.ones(1)}, phi=None, alpha=1.0, delta=options.delta)
