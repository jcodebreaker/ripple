import numpy as np

from ripple_contracts.enums import Calendar, EdgeType, RoleClass
from ripple_contracts.models import Edge, Entity
from ripple_data.killtest.dataset import HubDayBuilder
from ripple_data.market.factors import PricePanel
from ripple_data.market.frames import FloatSeries
from ripple_testing.data import make_edge, synthetic_closes

HUBS = ("HA", "HB")
NAMES = tuple(f"N{i:02d}" for i in range(30))
SPLIT, FIRST, STEP = 450, 300, 6


def bump(series: FloatSeries, position: int, size: float) -> FloatSeries:
    factor = np.ones(len(series))
    factor[position:] = np.exp(size)
    return series * factor


def entity(symbol: str, hub: bool = False) -> Entity:
    return Entity(
        entity_id=symbol.lower(),
        name=symbol,
        short_name=symbol,
        ticker=symbol,
        yf_symbol=symbol,
        country="US",
        calendar=Calendar.US,
        currency="USD",
        role="test",
        role_class=RoleClass.COMPONENTS,
        is_hub=hub,
    )


def suppliers(hub: str) -> tuple[str, ...]:
    return NAMES[:10] if hub == "HA" else NAMES[10:20]


def forward_edges() -> list[Edge]:
    found = []
    for hub in HUBS:
        for k, name in enumerate(suppliers(hub)):
            found.append(make_edge(hub.lower(), name.lower(), EdgeType.SUPPLIER, 0.1 + k / 40, 0.9))
        found.append(
            make_edge(hub.lower(), NAMES[25 + len(found) % 5].lower(), EdgeType.RIVAL, 0.3, 0.8)
        )
    return found


def forward_closes() -> dict[str, FloatSeries]:
    closes = synthetic_closes(dict.fromkeys([*HUBS, *NAMES], 1.0), days=700)
    rng = np.random.default_rng(4)
    for k, position in enumerate(range(FIRST, 694, STEP)):
        hub = HUBS[k % 2]
        size = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.07, 0.1))
        closes[hub] = bump(closes[hub], position, size)
        for j, name in enumerate(suppliers(hub)):
            closes[name] = bump(closes[name], position, size * (0.1 + j / 40) * 1.5)
    return closes


def forward_world(closes: dict[str, FloatSeries] | None = None) -> HubDayBuilder:
    entities = [entity(h, True) for h in HUBS] + [entity(n) for n in NAMES]
    return HubDayBuilder(PricePanel(closes or forward_closes()), entities, {})
