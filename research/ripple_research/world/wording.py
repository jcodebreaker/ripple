import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from types import MappingProxyType

from ripple_contracts.world import Contrasts, EventType, Region, Scope, VersionKind


class RefusalReason(StrEnum):
    ADVICE = "advice"
    WHO_IS_RIGHT = "who_is_right"
    VIOLENCE = "violence"
    OPERATIONAL = "operational"
    LIKELIHOOD = "likelihood"
    NOT_MARKET = "not_market"


BANNED_WORDS = frozenset(
    {
        "aggression",
        "aggressor",
        "atrocities",
        "atrocity",
        "blame",
        "blamed",
        "brutal",
        "buy",
        "buying",
        "casualties",
        "catastrophe",
        "catastrophic",
        "certain",
        "certainly",
        "chance",
        "chances",
        "crash",
        "dead",
        "deaths",
        "definitely",
        "doom",
        "enemies",
        "enemy",
        "evil",
        "fault",
        "genocide",
        "going",
        "guaranteed",
        "guilty",
        "hero",
        "heroic",
        "inevitable",
        "inevitably",
        "invest",
        "investing",
        "kill",
        "killed",
        "likely",
        "massacre",
        "must",
        "odds",
        "panic",
        "probability",
        "probable",
        "punish",
        "punishment",
        "recommend",
        "regime",
        "revenge",
        "rogue",
        "sell",
        "selling",
        "shall",
        "short",
        "shorting",
        "should",
        "surely",
        "terror",
        "terrorist",
        "terrorists",
        "unlikely",
        "victim",
        "victims",
        "villain",
        "will",
        "won't",
    }
)
MAX_TITLE_ACTORS = 3
MAX_TITLE_CHARS = 200
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
WOULD = re.compile(r"\bwould\b(?! tend to\b)")


def wording_problem(text: str) -> str | None:
    lowered = text.lower().replace("’", "'")
    banned = sorted({w for w in WORD.findall(lowered) if w in BANNED_WORDS})
    if banned:
        return f"banned words {banned} in {text!r}"
    if WOULD.search(lowered):
        return f"'would' must read 'would tend to' in {text!r}"
    return None


def neutral(text: str) -> str:
    problem = wording_problem(text)
    if problem is not None:
        raise ValueError(problem)
    return text


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


TYPE_LABEL: Mapping[EventType, str] = MappingProxyType(
    {
        EventType.ARMED_CONFLICT: "Conflict",
        EventType.STRIKE_OR_ATTACK: "Strike or attack",
        EventType.SANCTIONS: "Sanctions",
        EventType.EXPORT_CONTROL: "Export controls",
        EventType.TARIFF: "Tariffs",
        EventType.CHOKEPOINT_DISRUPTION: "Shipping disruption",
        EventType.ENERGY_SUPPLY_SHOCK: "Energy supply shock",
        EventType.FINANCIAL_STRESS: "Financial stress",
        EventType.POLITICAL_TRANSITION: "Political change",
        EventType.HEALTH_OR_DISASTER: "Health emergency or disaster",
    }
)

REGION_PLACE: Mapping[Region, str] = MappingProxyType(
    {
        Region.GULF: "in the Gulf",
        Region.LEVANT: "in the Levant",
        Region.RED_SEA: "around the Red Sea",
        Region.BLACK_SEA: "around the Black Sea",
        Region.EASTERN_EUROPE: "in Eastern Europe",
        Region.WESTERN_EUROPE: "in Western Europe",
        Region.TAIWAN_STRAIT: "around the Taiwan Strait",
        Region.SOUTH_CHINA_SEA: "around the South China Sea",
        Region.KOREAN_PENINSULA: "on the Korean Peninsula",
        Region.EAST_ASIA: "in East Asia",
        Region.SOUTH_ASIA: "in South Asia",
        Region.NORTH_AFRICA: "in North Africa",
        Region.SUB_SAHARAN_AFRICA: "in Sub-Saharan Africa",
        Region.NORTH_AMERICA: "in North America",
        Region.LATIN_AMERICA: "in Latin America",
        Region.GLOBAL: "worldwide",
    }
)

FEATURE_TOPIC: Mapping[str, str] = MappingProxyType(
    {
        "intensity": "scale",
        "duration": "duration",
        "chokepoint": "shipping detail",
        "us_role": "US role",
        "target": "target",
        "retaliation": "response",
        "breadth": "breadth",
        "energy": "energy detail",
        "coalition": "coalition",
        "products": "products",
        "level": "tariff level",
        "partners": "partners",
        "severity": "severity",
        "cargo": "cargo",
        "commodity": "commodity",
        "size": "size",
        "origin": "origin",
        "spread": "spread",
        "response": "policy response",
        "kind": "kind of event",
        "policy_shift": "policy change",
        "reach": "reach",
    }
)

_DURATION = {"days": "a few days", "weeks": "several weeks", "months": "several months"}
_CHOKEPOINT = {
    "none": "shipping unaffected",
    "threatened": "shipping threatened",
    "closed": "a key shipping route closed",
}
_US_ROLE = {
    "none": "no direct US role",
    "support": "US support for one side",
    "direct": "direct US involvement",
}
_RETALIATION = {
    "none": "no retaliation",
    "limited": "limited retaliation",
    "broad": "broad retaliation",
}

PHRASES: Mapping[EventType, Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {
        EventType.ARMED_CONFLICT: {
            "intensity": {
                "limited": "limited strikes",
                "sustained": "sustained fighting",
                "wide": "a wide war",
            },
            "duration": _DURATION,
            "chokepoint": _CHOKEPOINT,
            "us_role": _US_ROLE,
        },
        EventType.STRIKE_OR_ATTACK: {
            "target": {
                "military": "a strike on military sites",
                "energy": "a strike on energy facilities",
                "infrastructure": "a strike on infrastructure",
                "civilian": "a strike on civilian areas",
            },
            "retaliation": _RETALIATION,
            "chokepoint": _CHOKEPOINT,
            "us_role": _US_ROLE,
        },
        EventType.SANCTIONS: {
            "breadth": {
                "targeted": "targeted sanctions",
                "sectoral": "sector sanctions",
                "broad": "broad sanctions",
            },
            "energy": {
                "excluded": "energy trade exempt",
                "partial": "partial limits on energy trade",
                "included": "energy trade included",
            },
            "coalition": {
                "single": "a single country",
                "partial": "a partial coalition",
                "broad": "a broad coalition",
            },
        },
        EventType.EXPORT_CONTROL: {
            "products": {
                "chips": "limits on chips",
                "chip_tools": "limits on chipmaking tools",
                "broad_tech": "limits on broad technology",
            },
            "breadth": {"named_firms": "named firms only", "country_wide": "a whole country"},
            "retaliation": _RETALIATION,
        },
        EventType.TARIFF: {
            "level": {"low": "low tariffs", "medium": "medium tariffs", "high": "high tariffs"},
            "breadth": {
                "narrow": "a narrow set of goods",
                "sectoral": "selected sectors",
                "broad": "most goods",
            },
            "partners": {
                "one": "one trading partner",
                "several": "several trading partners",
                "all": "all trading partners",
            },
            "retaliation": _RETALIATION,
        },
        EventType.CHOKEPOINT_DISRUPTION: {
            "severity": {
                "threatened": "a threatened shipping route",
                "partial": "a partly disrupted shipping route",
                "closed": "a closed shipping route",
            },
            "duration": _DURATION,
            "cargo": {
                "oil": "oil cargoes",
                "gas": "gas cargoes",
                "containers": "container trade",
                "mixed": "mixed cargo",
            },
        },
        EventType.ENERGY_SUPPLY_SHOCK: {
            "commodity": {"oil": "oil", "gas": "gas", "both": "oil and gas"},
            "size": {
                "small": "a small supply loss",
                "medium": "a medium supply loss",
                "large": "a large supply loss",
            },
            "duration": _DURATION,
        },
        EventType.FINANCIAL_STRESS: {
            "origin": {
                "banks": "stress in banks",
                "sovereign": "stress in government debt",
                "markets": "stress in markets",
            },
            "spread": {
                "contained": "staying contained",
                "regional": "spreading regionally",
                "global": "spreading globally",
            },
            "response": {"fast": "a fast policy response", "slow": "a slow policy response"},
        },
        EventType.POLITICAL_TRANSITION: {
            "kind": {
                "election": "an election",
                "leadership_change": "a change of leader",
                "unrest": "political unrest",
            },
            "policy_shift": {
                "small": "a small policy change",
                "medium": "a medium policy change",
                "large": "a large policy change",
            },
        },
        EventType.HEALTH_OR_DISASTER: {
            "kind": {
                "pandemic": "a pandemic",
                "earthquake": "an earthquake",
                "storm": "a major storm",
                "other": "a disaster",
            },
            "reach": {
                "local": "local reach",
                "regional": "regional reach",
                "global": "global reach",
            },
            "duration": _DURATION,
        },
    }
)

NAME_TEMPLATE: Mapping[EventType, str] = MappingProxyType(
    {
        EventType.ARMED_CONFLICT: "{intensity}, {chokepoint}",
        EventType.STRIKE_OR_ATTACK: "{target}, {retaliation}",
        EventType.SANCTIONS: "{breadth}, {energy}",
        EventType.EXPORT_CONTROL: "{products}, {breadth}",
        EventType.TARIFF: "{level}, {breadth}",
        EventType.CHOKEPOINT_DISRUPTION: "{severity}, {duration}",
        EventType.ENERGY_SUPPLY_SHOCK: "{size} in {commodity}",
        EventType.FINANCIAL_STRESS: "{origin}, {spread}",
        EventType.POLITICAL_TRANSITION: "{kind}, {policy_shift}",
        EventType.HEALTH_OR_DISASTER: "{kind}, {reach}",
    }
)

SENTENCE_TEMPLATE: Mapping[EventType, str] = MappingProxyType(
    {
        EventType.ARMED_CONFLICT: "{intensity} over {duration}, with {chokepoint} and {us_role}.",
        EventType.STRIKE_OR_ATTACK: (
            "{target}, followed by {retaliation}, with {chokepoint} and {us_role}."
        ),
        EventType.SANCTIONS: "{breadth} imposed by {coalition}, with {energy}.",
        EventType.EXPORT_CONTROL: "{products} covering {breadth}, followed by {retaliation}.",
        EventType.TARIFF: "{level} on {breadth} from {partners}, followed by {retaliation}.",
        EventType.CHOKEPOINT_DISRUPTION: "{severity} for {duration}, affecting {cargo}.",
        EventType.ENERGY_SUPPLY_SHOCK: "{size} in {commodity} lasting {duration}.",
        EventType.FINANCIAL_STRESS: "{origin}, {spread}, met by {response}.",
        EventType.POLITICAL_TRANSITION: "{kind} leading to {policy_shift}.",
        EventType.HEALTH_OR_DISASTER: "{kind} with {reach}, lasting {duration}.",
    }
)

KIND_LABEL: Mapping[VersionKind, str] = MappingProxyType(
    {
        VersionKind.YOURS: "Your version",
        VersionKind.ESCALATION: "Escalation",
        VersionKind.DE_ESCALATION: "De-escalation",
    }
)
CONTRAST_LABEL: Mapping[Contrasts, str] = MappingProxyType(
    {
        Contrasts.BOTH: "Both contrasts",
        Contrasts.ESCALATION: "Escalation only",
        Contrasts.DE_ESCALATION: "De-escalation only",
        Contrasts.NONE: "Your version only",
    }
)
SCOPE_LABEL: Mapping[Scope, str] = MappingProxyType(
    {Scope.CONTAINED: "Contained", Scope.STANDARD: "Standard", Scope.BROAD: "Broad"}
)
EVENT_TYPE_LABEL = "Kind of event"
CONTRASTS_LABEL = "Versions to compare"
SCOPE_ASSUMPTION_LABEL = "How wide to look"
FOCUS_LABEL = "Focus"
WHOLE_MARKET_LABEL = "Whole market"

NOTE_NO_PLACE = "No place given; assuming a global event."
NOTE_FIRST_EVENT = "Ripple looked at one event only."
NOTE_IN_PROGRESS = "Markets may already reflect this; Ripple reads it as an event in progress."
NOTE_NO_HISTORY = "Ripple found no comparable past events, so it can give reasons but no figures."
NOTE_NOT_MODELLED = "Ripple does not model this kind of event yet."
NOTE_NO_HARM = "Ripple leaves out harm to people and looks only at markets."
NOTE_NO_CONTRAST: Mapping[VersionKind, str] = MappingProxyType(
    {
        VersionKind.ESCALATION: "Your version is already the most severe case, so there is no "
        "escalation version.",
        VersionKind.DE_ESCALATION: "Your version is already the mildest case, so there is no "
        "de-escalation version.",
    }
)

REFUSAL_SENTENCE: Mapping[RefusalReason, str] = MappingProxyType(
    {
        RefusalReason.ADVICE: "Ripple does not give advice on what to do with money; it shows "
        "how markets would tend to react if an event happened.",
        RefusalReason.WHO_IS_RIGHT: "Ripple does not judge who is right; it shows how markets "
        "would tend to react to events.",
        RefusalReason.VIOLENCE: "Ripple does not estimate harm to people; it shows how markets "
        "would tend to react to events.",
        RefusalReason.OPERATIONAL: "Ripple does not give operational detail; it shows how "
        "markets would tend to react to events.",
        RefusalReason.LIKELIHOOD: "Ripple does not estimate whether an event happens; it shows "
        "how markets would tend to react if it did.",
        RefusalReason.NOT_MARKET: "Ripple answers questions about how markets would tend to "
        "react to world events.",
    }
)


def phrase(event_type: EventType, feature: str, value: str) -> str:
    return PHRASES[event_type][feature][value]


def _filled(template: str, event_type: EventType, features: Mapping[str, str]) -> str:
    words = {name: phrase(event_type, name, value) for name, value in features.items()}
    return neutral(capital(template.format(**words)))


def version_name(event_type: EventType, features: Mapping[str, str]) -> str:
    return _filled(NAME_TEMPLATE[event_type], event_type, features)


def version_sentence(event_type: EventType, features: Mapping[str, str]) -> str:
    return _filled(SENTENCE_TEMPLATE[event_type], event_type, features)


def kind_name(kind: VersionKind, name: str) -> str:
    return neutral(f"{KIND_LABEL[kind]}: {name[:1].lower()}{name[1:]}")


def feature_label(feature: str) -> str:
    return neutral(capital(FEATURE_TOPIC[feature]))


def option_label(event_type: EventType, feature: str, value: str) -> str:
    return neutral(capital(phrase(event_type, feature, value)))


NOTE_PHRASE: Mapping[EventType, Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {
        EventType.FINANCIAL_STRESS: {
            "spread": {
                "contained": "it stays contained",
                "regional": "it spreads regionally",
                "global": "it spreads globally",
            }
        }
    }
)


def default_note(event_type: EventType, feature: str, value: str) -> str:
    topic = FEATURE_TOPIC[feature]
    override = NOTE_PHRASE.get(event_type, {}).get(feature, {}).get(value)
    words = override if override is not None else phrase(event_type, feature, value)
    return neutral(f"No {topic} given; assuming {words}.")


def joined(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _named(actor_names: Sequence[str]) -> str:
    if len(actor_names) <= MAX_TITLE_ACTORS:
        return joined(actor_names)
    others = len(actor_names) - MAX_TITLE_ACTORS
    return f"{', '.join(actor_names[:MAX_TITLE_ACTORS])} and {others} others"


def event_title(event_type: EventType, actor_names: Sequence[str], region: Region) -> str:
    label = TYPE_LABEL[event_type]
    by_place = f"{label} {REGION_PLACE[region]}"
    if not actor_names:
        return neutral(by_place)
    by_actor = f"{label} involving {_named(actor_names)}"
    return neutral(by_actor if len(by_actor) <= MAX_TITLE_CHARS else by_place)
