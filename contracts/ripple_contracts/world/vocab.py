import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from types import MappingProxyType
from typing import Literal, get_args


class EventType(StrEnum):
    ARMED_CONFLICT = "armed_conflict"
    STRIKE_OR_ATTACK = "strike_or_attack"
    SANCTIONS = "sanctions"
    EXPORT_CONTROL = "export_control"
    TARIFF = "tariff"
    CHOKEPOINT_DISRUPTION = "chokepoint_disruption"
    ENERGY_SUPPLY_SHOCK = "energy_supply_shock"
    FINANCIAL_STRESS = "financial_stress"
    POLITICAL_TRANSITION = "political_transition"
    HEALTH_OR_DISASTER = "health_or_disaster"


class Region(StrEnum):
    GULF = "gulf"
    LEVANT = "levant"
    RED_SEA = "red_sea"
    BLACK_SEA = "black_sea"
    EASTERN_EUROPE = "eastern_europe"
    WESTERN_EUROPE = "western_europe"
    TAIWAN_STRAIT = "taiwan_strait"
    SOUTH_CHINA_SEA = "south_china_sea"
    KOREAN_PENINSULA = "korean_peninsula"
    EAST_ASIA = "east_asia"
    SOUTH_ASIA = "south_asia"
    NORTH_AFRICA = "north_africa"
    SUB_SAHARAN_AFRICA = "sub_saharan_africa"
    NORTH_AMERICA = "north_america"
    LATIN_AMERICA = "latin_america"
    GLOBAL = "global"


class Channel(StrEnum):
    OIL = "oil"
    NATURAL_GAS = "natural_gas"
    GOLD_HAVEN = "gold_haven"
    RATES = "rates"
    DOLLAR = "dollar"
    SHIPPING = "shipping"
    GRAINS = "grains"
    EQUITY_RISK = "equity_risk"
    CREDIT = "credit"
    DEFENCE = "defence"
    CHIPS = "chips"
    CHINA_EQUITY = "china_equity"
    EMERGING = "emerging"
    INDUSTRIAL_METALS = "industrial_metals"


class ChannelUnit(StrEnum):
    LOG_RETURN = "log_return"
    YIELD_CHANGE = "yield_change"


class Scope(StrEnum):
    CONTAINED = "contained"
    STANDARD = "standard"
    BROAD = "broad"


class Contrasts(StrEnum):
    BOTH = "both"
    ESCALATION = "escalation"
    DE_ESCALATION = "de_escalation"
    NONE = "none"


class VersionKind(StrEnum):
    YOURS = "yours"
    ESCALATION = "escalation"
    DE_ESCALATION = "de_escalation"


class Ring(IntEnum):
    MARKET = 0
    GROUPS = 1
    STOCKS = 2


class CatalogueKind(StrEnum):
    INDEX = "index"
    SECTOR_FUND = "sector_fund"
    INDUSTRY_FUND = "industry_fund"
    ASSET_FUND = "asset_fund"
    COMMODITY = "commodity"
    RATE = "rate"
    CURRENCY = "currency"
    STOCK = "stock"


class Depth(StrEnum):
    DEEP = "deep"
    LIGHT = "light"


class Basis(StrEnum):
    OWN = "own"
    SECTOR = "sector"
    MARKET = "market"


class Horizon(StrEnum):
    H1 = "h1"
    H5 = "h5"
    H20 = "h20"


class Spread(StrEnum):
    AGREE = "agree"
    DIFFER_IN_SIZE = "differ_in_size"
    DIFFER_IN_DIRECTION = "differ_in_direction"


class NewsCall(StrEnum):
    POINTS_TO = "points_to"
    CONSISTENT = "consistent"
    AGAINST = "against"
    NO_SIGNAL = "no_signal"


class ChannelReach(StrEnum):
    NO = "no"
    UNLIKELY = "unlikely"
    POSSIBLE = "possible"
    YES = "yes"


class ChannelDirection(StrEnum):
    SAME_AS_HISTORY = "same_as_history"
    OPPOSITE = "opposite"
    UNCLEAR = "unclear"


class ChannelStrength(StrEnum):
    MUCH_WEAKER = "much_weaker"
    WEAKER = "weaker"
    TYPICAL = "typical"
    STRONGER = "stronger"
    MUCH_STRONGER = "much_stronger"


class ChannelTiming(StrEnum):
    SAME_SESSION = "same_session"
    NEXT_SESSION = "next_session"
    GRADUAL = "gradual"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SelectionReason(StrEnum):
    MARKET_RING = "market_ring"
    SCORE = "score"
    NAMED = "named"
    RESEARCH_FACT = "research_fact"


type WorldQuantile = Literal["p10", "p50", "p90"]

WORLD_QUANTILES: tuple[WorldQuantile, ...] = get_args(WorldQuantile.__value__)
WHOLE_MARKET = "whole_market"
MARKET_SYMBOL = "^GSPC"
HORIZON_SESSIONS: Mapping[Horizon, int] = MappingProxyType(
    {Horizon.H1: 1, Horizon.H5: 5, Horizon.H20: 20}
)
ACTOR = re.compile(r"[A-Z]{2}")
CONFIDENCE_ORDER: tuple[Confidence, ...] = tuple(Confidence)

CHANNEL_YARDSTICKS: Mapping[Channel, tuple[str, ...]] = MappingProxyType(
    {
        Channel.OIL: ("BZ=F", "CL=F"),
        Channel.NATURAL_GAS: ("NG=F",),
        Channel.GOLD_HAVEN: ("GC=F",),
        Channel.RATES: ("^TNX",),
        Channel.DOLLAR: ("DX-Y.NYB",),
        Channel.SHIPPING: ("BDRY",),
        Channel.GRAINS: ("ZW=F",),
        Channel.EQUITY_RISK: ("^GSPC", "^VIX"),
        Channel.CREDIT: ("HYG",),
        Channel.DEFENCE: ("ITA",),
        Channel.CHIPS: ("SOXX",),
        Channel.CHINA_EQUITY: ("FXI",),
        Channel.EMERGING: ("EEM",),
        Channel.INDUSTRIAL_METALS: ("HG=F",),
    }
)
CHANNEL_UNIT: Mapping[Channel, ChannelUnit] = MappingProxyType(
    {c: ChannelUnit.YIELD_CHANGE if c is Channel.RATES else ChannelUnit.LOG_RETURN for c in Channel}
)
YARDSTICK_CHANNEL: Mapping[str, Channel] = MappingProxyType(
    {symbol: channel for channel, symbols in CHANNEL_YARDSTICKS.items() for symbol in symbols}
)
YARDSTICK_SYMBOLS: tuple[str, ...] = tuple(sorted(YARDSTICK_CHANNEL))


@dataclass(frozen=True)
class Feature:
    values: tuple[str, ...]
    default: str


def _f(values: str, default: str) -> Feature:
    return Feature(tuple(values.split()), default)


DAYS_WEEKS_MONTHS = _f("days weeks months", "weeks")
CHOKEPOINT = _f("none threatened closed", "none")
US_ROLE = _f("none support direct", "none")
RETALIATION_LIMITED = _f("none limited broad", "limited")

FEATURES: Mapping[EventType, Mapping[str, Feature]] = MappingProxyType(
    {
        EventType.ARMED_CONFLICT: MappingProxyType(
            {
                "intensity": _f("limited sustained wide", "limited"),
                "duration": DAYS_WEEKS_MONTHS,
                "chokepoint": CHOKEPOINT,
                "us_role": US_ROLE,
            }
        ),
        EventType.STRIKE_OR_ATTACK: MappingProxyType(
            {
                "target": _f("military energy infrastructure civilian", "military"),
                "retaliation": RETALIATION_LIMITED,
                "chokepoint": CHOKEPOINT,
                "us_role": US_ROLE,
            }
        ),
        EventType.SANCTIONS: MappingProxyType(
            {
                "breadth": _f("targeted sectoral broad", "sectoral"),
                "energy": _f("excluded partial included", "excluded"),
                "coalition": _f("single partial broad", "partial"),
            }
        ),
        EventType.EXPORT_CONTROL: MappingProxyType(
            {
                "products": _f("chips chip_tools broad_tech", "chips"),
                "breadth": _f("named_firms country_wide", "named_firms"),
                "retaliation": _f("none limited broad", "none"),
            }
        ),
        EventType.TARIFF: MappingProxyType(
            {
                "level": _f("low medium high", "medium"),
                "breadth": _f("narrow sectoral broad", "sectoral"),
                "partners": _f("one several all", "one"),
                "retaliation": RETALIATION_LIMITED,
            }
        ),
        EventType.CHOKEPOINT_DISRUPTION: MappingProxyType(
            {
                "severity": _f("threatened partial closed", "partial"),
                "duration": DAYS_WEEKS_MONTHS,
                "cargo": _f("oil gas containers mixed", "mixed"),
            }
        ),
        EventType.ENERGY_SUPPLY_SHOCK: MappingProxyType(
            {
                "commodity": _f("oil gas both", "oil"),
                "size": _f("small medium large", "medium"),
                "duration": DAYS_WEEKS_MONTHS,
            }
        ),
        EventType.FINANCIAL_STRESS: MappingProxyType(
            {
                "origin": _f("banks sovereign markets", "banks"),
                "spread": _f("contained regional global", "contained"),
                "response": _f("fast slow", "fast"),
            }
        ),
        EventType.POLITICAL_TRANSITION: MappingProxyType(
            {
                "kind": _f("election leadership_change unrest", "election"),
                "policy_shift": _f("small medium large", "medium"),
            }
        ),
        EventType.HEALTH_OR_DISASTER: MappingProxyType(
            {
                "kind": _f("pandemic earthquake storm other", "other"),
                "reach": _f("local regional global", "regional"),
                "duration": DAYS_WEEKS_MONTHS,
            }
        ),
    }
)


def default_features(event_type: EventType) -> dict[str, str]:
    return {name: feature.default for name, feature in FEATURES[event_type].items()}


def features_problem(event_type: EventType, features: Mapping[str, str]) -> str | None:
    table = FEATURES[event_type]
    if set(features) != set(table):
        return f"features of {event_type} must be exactly {sorted(table)}"
    bad = sorted(name for name, value in features.items() if value not in table[name].values)
    return f"feature values not allowed for {event_type}: {bad}" if bad else None


def vocabulary_tables() -> dict[str, object]:
    return {
        "event_types": [t.value for t in EventType],
        "regions": [r.value for r in Region],
        "channels": {c.value: list(CHANNEL_YARDSTICKS[c]) for c in Channel},
        "channel_units": {c.value: CHANNEL_UNIT[c].value for c in Channel},
        "features": {
            t.value: {n: {"values": list(f.values), "default": f.default} for n, f in table.items()}
            for t, table in FEATURES.items()
        },
    }
