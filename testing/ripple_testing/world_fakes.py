from datetime import date

import numpy as np

from ripple_contracts.world import (
    CHANNEL_YARDSTICKS,
    MARKET_SYMBOL,
    AnalogueEvent,
    Catalogue,
    CatalogueKind,
    CatalogueRow,
    Channel,
    Depth,
    EventLibrary,
    EventType,
    Ring,
)
from ripple_testing.world_prices import Path, Planted, PlantedEvent

FAKE_AS_OF = date(2026, 12, 4)
PANEL_START = date(2016, 1, 4)
FAKE_CATALOGUE_VERSION = "fake-catalogue-1"
FAKE_LIBRARY_VERSION = "fake-events-1"
FAKE_SOURCE = "https://example.org/fake-world-events/"
FAKE_PUBLISHER = "Example Office of Invented Records"

_YARDSTICK_ROWS: dict[Channel, list[tuple[str, CatalogueKind, str]]] = {
    Channel.OIL: [
        ("yd_brent", CatalogueKind.COMMODITY, "Brent crude"),
        ("yd_wti", CatalogueKind.COMMODITY, "WTI crude"),
    ],
    Channel.NATURAL_GAS: [("yd_natgas", CatalogueKind.COMMODITY, "Natural gas")],
    Channel.GOLD_HAVEN: [("yd_gold", CatalogueKind.COMMODITY, "Gold")],
    Channel.RATES: [("yd_us10y", CatalogueKind.RATE, "US ten-year yield")],
    Channel.DOLLAR: [("yd_dollar", CatalogueKind.CURRENCY, "US dollar index")],
    Channel.SHIPPING: [("yd_shipping", CatalogueKind.ASSET_FUND, "Dry bulk shipping")],
    Channel.GRAINS: [("yd_wheat", CatalogueKind.COMMODITY, "Wheat")],
    Channel.CREDIT: [("yd_high_yield", CatalogueKind.ASSET_FUND, "High-yield bonds")],
    Channel.DEFENCE: [("yd_defence", CatalogueKind.INDUSTRY_FUND, "Aerospace and defence")],
    Channel.CHIPS: [("yd_chips", CatalogueKind.INDUSTRY_FUND, "Semiconductors")],
    Channel.CHINA_EQUITY: [("yd_china", CatalogueKind.ASSET_FUND, "China large caps")],
    Channel.EMERGING: [("yd_emerging", CatalogueKind.ASSET_FUND, "Emerging markets")],
    Channel.INDUSTRIAL_METALS: [("yd_copper", CatalogueKind.COMMODITY, "Copper")],
}


def _row(
    target_id: str,
    symbol: str,
    name: str,
    ring: Ring,
    kind: CatalogueKind,
    sector: str | None = None,
    yardstick_for: Channel | None = None,
    depth: Depth | None = None,
) -> CatalogueRow:
    return CatalogueRow(
        target_id=target_id,
        symbol=symbol,
        name=name,
        ring=ring,
        kind=kind,
        sector=sector,
        yardstick_for=yardstick_for,
        depth=depth,
    )


def fake_catalogue() -> Catalogue:
    index = CatalogueKind.INDEX
    rows = [
        _row("idx_sp500", MARKET_SYMBOL, "S&P 500", Ring.MARKET, index, None, Channel.EQUITY_RISK),
        _row("idx_vix", "^VIX", "Volatility index", Ring.MARKET, index, None, Channel.EQUITY_RISK),
        _row("idx_nasdaq100", "^NDX", "Nasdaq 100", Ring.MARKET, index),
        _row("idx_nyse", "^NYA", "NYSE Composite", Ring.MARKET, index),
        _row("idx_russell2000", "^RUT", "Russell 2000", Ring.MARKET, index),
        _row("sec_energy", "XLE", "Energy sector", Ring.GROUPS, CatalogueKind.SECTOR_FUND),
        _row(
            "sec_industrials", "XLI", "Industrials sector", Ring.GROUPS, CatalogueKind.SECTOR_FUND
        ),
        _row("sec_tech", "XLK", "Technology sector", Ring.GROUPS, CatalogueKind.SECTOR_FUND),
        _row("sec_financials", "XLF", "Financials sector", Ring.GROUPS, CatalogueKind.SECTOR_FUND),
        _row(
            "ind_airlines",
            "JETS",
            "Airlines",
            Ring.GROUPS,
            CatalogueKind.INDUSTRY_FUND,
            "sec_industrials",
        ),
        _row(
            "stk_northwind_air",
            "ZZNA",
            "Northwind Air",
            Ring.STOCKS,
            CatalogueKind.STOCK,
            "sec_industrials",
            None,
            Depth.LIGHT,
        ),
        _row(
            "stk_harbor_petroleum",
            "ZZHP",
            "Harbor Petroleum",
            Ring.STOCKS,
            CatalogueKind.STOCK,
            "sec_energy",
            None,
            Depth.LIGHT,
        ),
        _row(
            "stk_aegis_systems",
            "ZZAG",
            "Aegis Systems",
            Ring.STOCKS,
            CatalogueKind.STOCK,
            "sec_industrials",
            None,
            Depth.LIGHT,
        ),
        _row(
            "stk_silica_logic",
            "ZZSL",
            "Silica Logic",
            Ring.STOCKS,
            CatalogueKind.STOCK,
            "sec_tech",
            None,
            Depth.DEEP,
        ),
        _row(
            "stk_meridian_bank",
            "ZZMB",
            "Meridian Bank",
            Ring.STOCKS,
            CatalogueKind.STOCK,
            "sec_financials",
            None,
            Depth.LIGHT,
        ),
    ]
    for channel, entries in _YARDSTICK_ROWS.items():
        for (target_id, kind, name), symbol in zip(
            entries, CHANNEL_YARDSTICKS[channel], strict=False
        ):
            rows.append(_row(target_id, symbol, name, Ring.GROUPS, kind, None, channel))
    return Catalogue(
        catalogue_version=FAKE_CATALOGUE_VERSION, rows=sorted(rows, key=lambda r: r.target_id)
    )


_ALL_BUT_SHIPPING = [
    "BZ=F",
    "CL=F",
    "DX-Y.NYB",
    "GC=F",
    "HYG",
    "ITA",
    "SOXX",
    "^GSPC",
    "^TNX",
    "^VIX",
]
_WITH_SHIPPING = sorted([*_ALL_BUT_SHIPPING, "BDRY"])

_EVENTS: list[tuple[str, str, EventType, dict[str, str], date, str, list[str]]] = [
    (
        "amber_gate_clash_2018_07",
        "Amber Gate border clash",
        EventType.ARMED_CONFLICT,
        {"intensity": "limited", "duration": "days", "chokepoint": "none", "us_role": "none"},
        date(2018, 7, 18),
        "Invented officials described a brief exchange of fire along the invented Amber Gate line.",
        _ALL_BUT_SHIPPING,
    ),
    (
        "cobalt_strait_standoff_2018_11",
        "Cobalt Strait standoff",
        EventType.ARMED_CONFLICT,
        {
            "intensity": "limited",
            "duration": "weeks",
            "chokepoint": "threatened",
            "us_role": "support",
        },
        date(2018, 11, 14),
        "An invented navy said patrols in the invented Cobalt Strait would continue for weeks.",
        _WITH_SHIPPING,
    ),
    (
        "ember_ridge_war_2019_03",
        "Ember Ridge war",
        EventType.ARMED_CONFLICT,
        {"intensity": "wide", "duration": "months", "chokepoint": "none", "us_role": "support"},
        date(2019, 3, 13),
        "An invented ministry announced a wide campaign across the invented Ember Ridge region.",
        _WITH_SHIPPING,
    ),
    (
        "falcon_pier_strike_2019_07",
        "Falcon Pier strike",
        EventType.STRIKE_OR_ATTACK,
        {
            "target": "military",
            "retaliation": "limited",
            "chokepoint": "threatened",
            "us_role": "direct",
        },
        date(2019, 7, 24),
        "An invented command confirmed a strike on a military site at the invented Falcon Pier.",
        _WITH_SHIPPING,
    ),
    (
        "granite_refinery_strike_2021_08",
        "Granite refinery strike",
        EventType.STRIKE_OR_ATTACK,
        {"target": "energy", "retaliation": "none", "chokepoint": "none", "us_role": "none"},
        date(2021, 8, 11),
        "An invented operator said output at the invented Granite refinery was halted.",
        _WITH_SHIPPING,
    ),
    (
        "harbor_lane_closure_2022_08",
        "Harbor Lane closure",
        EventType.CHOKEPOINT_DISRUPTION,
        {"severity": "partial", "duration": "weeks", "cargo": "containers"},
        date(2022, 8, 17),
        "Invented carriers rerouted container ships away from the invented Harbor Lane.",
        _WITH_SHIPPING,
    ),
    (
        "iron_levy_round_2023_05",
        "Iron Levy tariff round",
        EventType.TARIFF,
        {"level": "high", "breadth": "broad", "partners": "all", "retaliation": "limited"},
        date(2023, 5, 17),
        "An invented trade office set broad duties on imports from every invented partner.",
        _WITH_SHIPPING,
    ),
    (
        "jade_channel_conflict_2024_08",
        "Jade Channel conflict",
        EventType.ARMED_CONFLICT,
        {
            "intensity": "sustained",
            "duration": "weeks",
            "chokepoint": "threatened",
            "us_role": "direct",
        },
        date(2024, 8, 21),
        "Invented forces exchanged strikes for several days near the invented Jade Channel.",
        _WITH_SHIPPING,
    ),
]


def fake_library() -> EventLibrary:
    events = [
        AnalogueEvent(
            event_id=event_id,
            name=name,
            event_type=event_type,
            features=features,
            first_session=first,
            source_url=f"{FAKE_SOURCE}{event_id}",
            publisher=FAKE_PUBLISHER,
            quote=quote,
            yardsticks_available=symbols,
        )
        for event_id, name, event_type, features, first, quote, symbols in _EVENTS
    ]
    return EventLibrary(library_version=FAKE_LIBRARY_VERSION, events=events)


PATH_SEED = 4242
_BASE_PATHS: dict[Channel, float] = {
    Channel.OIL: 0.040,
    Channel.GOLD_HAVEN: 0.012,
    Channel.EQUITY_RISK: -0.015,
    Channel.DEFENCE: 0.020,
    Channel.SHIPPING: 0.030,
    Channel.CREDIT: -0.006,
    Channel.RATES: -0.080,
    Channel.DOLLAR: 0.004,
    Channel.CHIPS: -0.010,
}
_EXTRAS = {"ZZNA": -0.030, "ZZAG": 0.020, "ZZHP": 0.015}


def _paths(index: int) -> dict[Channel, Path]:
    rng = np.random.default_rng(PATH_SEED + index)
    paths: dict[Channel, Path] = {}
    for channel, base in _BASE_PATHS.items():
        h1 = base * float(rng.uniform(-0.5, 2.0))
        h5 = h1 * float(rng.uniform(0.3, 1.8))
        h20 = h5 * float(rng.uniform(-0.5, 1.5))
        paths[channel] = (h1, h5, h20)
    return paths


def fake_planted() -> Planted:
    events = [PlantedEvent(row[0], row[4], _paths(i), _EXTRAS) for i, row in enumerate(_EVENTS)]
    yardstick_betas = {symbol: 0.5 for symbols in CHANNEL_YARDSTICKS.values() for symbol in symbols}
    yardstick_betas["^VIX"] = -4.0
    yardstick_betas["^TNX"] = 3.0
    yardstick_betas[MARKET_SYMBOL] = 1.0
    market_like = {Channel.EQUITY_RISK: 1.0}
    exposures: dict[str, dict[Channel, float]] = {
        "^NDX": {Channel.EQUITY_RISK: 1.15, Channel.CHIPS: 0.2},
        "^NYA": market_like,
        "^RUT": {Channel.EQUITY_RISK: 1.2, Channel.CREDIT: 0.3},
        "XLE": {Channel.EQUITY_RISK: 0.8, Channel.OIL: 0.6},
        "XLI": {Channel.EQUITY_RISK: 1.0, Channel.DEFENCE: 0.3},
        "XLK": {Channel.EQUITY_RISK: 1.2, Channel.CHIPS: 0.5},
        "XLF": {Channel.EQUITY_RISK: 1.1, Channel.CREDIT: 0.4, Channel.RATES: 0.05},
        "JETS": {Channel.EQUITY_RISK: 1.1, Channel.OIL: -0.5},
        "ZZNA": {Channel.EQUITY_RISK: 1.2, Channel.OIL: -0.7},
        "ZZHP": {Channel.EQUITY_RISK: 0.9, Channel.OIL: 0.8},
        "ZZAG": {Channel.EQUITY_RISK: 0.8, Channel.DEFENCE: 0.9},
        "ZZSL": {Channel.EQUITY_RISK: 1.3, Channel.CHIPS: 0.9},
        "ZZMB": {Channel.EQUITY_RISK: 1.0},
    }
    return Planted(yardstick_betas=yardstick_betas, exposures=exposures, events=events)
