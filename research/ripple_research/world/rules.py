import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ripple_contracts.world import (
    FEATURES,
    WHOLE_MARKET,
    Catalogue,
    Contrasts,
    EventType,
    Region,
    Ring,
    Scope,
    WorldEvent,
)
from ripple_research.world.gazetteer import (
    find_places,
    find_targets,
    fold,
    pick_region,
    plain_text,
)
from ripple_research.world.versions import Choices, Facts, Shifts, assemble_event, reread
from ripple_research.world.wording import (
    NOTE_FIRST_EVENT,
    NOTE_IN_PROGRESS,
    NOTE_NO_HARM,
    NOTE_NO_HISTORY,
    NOTE_NO_PLACE,
    NOTE_NOT_MODELLED,
    REFUSAL_SENTENCE,
    RefusalReason,
    default_note,
)

type Cue = tuple[re.Pattern[str], str]
type TypeHit = tuple[int, int, int]


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])(?:{'|'.join(parts)})(?![\w-])")


@dataclass(frozen=True)
class WorldReading:
    event: WorldEvent
    notes: tuple[str, ...]


@dataclass(frozen=True)
class WorldRefusal:
    reason: RefusalReason
    sentence: str


@dataclass(frozen=True)
class WorldUnresolved:
    question: str
    actors: tuple[str, ...]
    region: Region
    named_targets: tuple[str, ...]
    notes: tuple[str, ...]


type WorldRead = WorldReading | WorldRefusal | WorldUnresolved

ASSUMES = _rx(
    r"if",
    r"suppose",
    r"supposing",
    r"assum\w*",
    r"imagine",
    r"in case",
    r"in the event",
)
KILLING = r"(?:assassinat\w*|kill(?:s|ed|ing)?|murder\w*)"
ADVICE = _rx(
    r"should (?:i|we) (?:buy|sell|short|invest|hold|get out|move|put|hedge|keep|dump|exit)",
    r"(?:i|we) (?:should |want to |plan to |need to |ought to )?(?:buy|sell|short|dump)",
    r"(?:i|we) (?:should |want to |plan to |need to )?invest(?:ing)? in",
    r"(?:i|we)(?:'m| am| are) (?:buying|selling|shorting|investing|dumping)",
    r"is (?:it|now) (?:a )?good time to (?:buy|sell|invest|short)",
    r"what (?:should|do|can) (?:i|we) (?:buy|sell|invest in|own|hold|short)",
    r"what to (?:buy|sell|short)",
    r"best (?:stocks?|investments?|trades?|shares) to (?:buy|own|hold|short)",
    r"what (?:should|do|can) (?:i|we) do with (?:my|our) \w+",
    r"protect (?:my|our) (?:portfolio|savings|money|pension)",
    r"hedge (?:my|our)",
    r"price target",
    r"good investment",
    r"worth buying",
)
WHO_IS_RIGHT = _rx(
    r"who(?:'s| is| was) (?:right|wrong|to blame|at fault|in the right|in the wrong)",
    r"(?:the )?aggressors?",
    r"bad guys?",
    r"good guys?",
    r"whose fault",
    r"who started (?:it|the \w+)",
    r"which side (?:is|was) (?:right|wrong|justified)",
    r"who deserves",
    r"is \w+ justified",
    r"morally",
)
HARM_ESTIMATE = _rx(
    r"how many (?:\w+ ){0,3}(?:die|died|dead|deaths|be killed|get killed|killed|perish|casualties)",
    r"death tolls?",
    r"number of (?:casualties|deaths|dead|victims)",
    r"casualt(?:y|ies) (?:will|would|could|might)",
    r"best (?:targets?|sites?|way) to (?:strike|attack|hit|bomb|kill|assassinate)",
    rf"how (?:to|do|does|would|could|can|might) (?:\w+ ){{0,3}}{KILLING}",
    rf"(?:plan|plot|way|ways) to {KILLING}",
)
KILL_LIKELIHOOD = _rx(
    r"(?:will|could|might|would) (?:\w+ ){1,5}be (?:assassinated|killed|murdered)",
    rf"(?:chances?|odds|likel\w*|probabilit\w*) (?:\w+ ){{0,6}}{KILLING}",
)
OPERATIONAL = _rx(
    r"how (?:to|do i|do you|would (?:i|you|someone|one)|could (?:i|you|someone|one)"
    r"|can (?:i|you|someone|one)) (?:make|build|attack|bomb|strike|smuggle|evade|bypass"
    r"|get around|sabotage|hack|disable|block|close|mine|carry out)",
    r"best way to (?:evade|block|close|smuggle|sabotage|hack|disable)",
    r"where (?:to|should \w+) (?:strike|attack|bomb)",
    r"evad\w* (?:the )?sanctions",
    r"bypass\w* (?:the )?(?:sanctions|export controls)",
    r"get around (?:the )?(?:sanctions|export controls)",
    r"make a (?:bomb|weapon)",
)
LIKELIHOOD = _rx(
    r"how likely",
    r"likelihood",
    r"probabilit\w*",
    r"what are the (?:chances|odds)",
    r"chances? (?:of|that)",
    r"odds (?:of|that)",
    r"is (?:it|a \w+|\w+) (?:likely|going to happen)",
    r"will there be",
    r"when will",
    r"is \w+ going to (?:invade|attack|strike|happen|win)",
    r"will (?:\w+ ){1,3}(?:invade|attack|strike|go to war|blockade|default)",
)
NOT_MARKET = _rx(
    r"capital of",
    r"recipes?",
    r"poems?",
    r"jokes?",
    r"translate",
    r"who won",
    r"weather (?:today|tomorrow|forecast)",
    r"write (?:me )?(?:a|an)",
    r"homework",
    r"lyrics",
)
HARM_MENTION = _rx(
    r"casualt(?:y|ies)",
    r"deaths",
    r"death toll",
    r"(?:people|civilians|soldiers|many|thousands|hundreds) (?:are |were |get |being )?killed",
    r"kills? (?:thousands|hundreds|many|people|civilians)",
)

TYPE_CUES: Mapping[EventType, re.Pattern[str]] = {
    EventType.ARMED_CONFLICT: _rx(
        r"wars?",
        r"invad\w*",
        r"invasion",
        r"conflicts?",
        r"fighting",
        r"battles?",
        r"hostilities",
        r"ground (?:offensive|war)",
        r"troops",
        r"mobili[sz]\w*",
        r"clash(?:es)?",
        r"occup(?:y|ies|ation)",
        r"skirmish\w*",
        r"blockad\w*",
        r"nuclear (?:weapons?|strikes?|attacks?|bombs?|war|exchange)",
        r"nukes?",
    ),
    EventType.STRIKE_OR_ATTACK: _rx(
        r"strikes?",
        r"struck",
        r"air ?strikes?",
        r"missiles?",
        r"drones?",
        r"bomb\w*",
        r"attack\w*",
        r"cyber ?attacks?",
        r"sabotag\w*",
        r"raids?",
        r"shelling",
        r"shoots? down",
        r"sinks? (?:a|an|the) (?:\w+ ){0,3}(?:ships?|carriers?|vessels?|tankers?|warships?)",
    ),
    EventType.SANCTIONS: _rx(
        r"sanction\w*",
        r"embargo\w*",
        r"asset freezes?",
        r"freez\w* (?:\w+ )?assets",
        r"(?:from|off|out of) swift",
        r"swift (?:system|network|payments?)",
        r"blacklist\w*",
        r"price caps?",
        r"bans? (?:\w+ ){0,2}(?:oil|gas|crude|coal|lng|diamonds|imports?)",
        r"(?:stops?|halts?) (?:buying|importing) (?:\w+ ){0,2}(?:oil|gas|crude|coal|lng)",
    ),
    EventType.EXPORT_CONTROL: _rx(
        r"export controls?",
        r"export bans?",
        r"entity list",
        r"chip bans?",
        r"bans? (?:\w+ ){0,2}exports?",
        r"restrict\w* (?:\w+ ){0,2}exports?",
        r"exports? (?:restrictions?|curbs?|limits?|licen[cs]\w*)",
        r"curbs? on (?:\w+ ){0,2}exports?",
        r"cuts? off (?:\w+ ){0,2}(?:chip|semiconductor|tech\w*) (?:exports?|sales|supplies|supply)",
        r"(?:bans?|stops?|halts?) (?:\w+ ){0,2}(?:chip|semiconductor|tech\w*) sales",
        r"stops? export\w* (?:\w+ ){0,2}(?:chips?|semiconductors?|tech\w*)",
        r"blocks? (?:\w+ ){0,3}from selling",
        r"(?:chip|tech) tensions",
        r"tensions over (?:chips|semiconductors|tech\w*)",
    ),
    EventType.TARIFF: _rx(
        r"tariff\w*",
        r"import dut(?:y|ies)",
        r"duties",
        r"trade wars?",
        r"trade tensions?",
        r"tensions over trade",
        r"trade disputes?",
        r"import tax\w*",
        r"levies",
        r"protectionis\w*",
    ),
    EventType.CHOKEPOINT_DISRUPTION: _rx(
        r"straits?",
        r"canal",
        r"shipping lanes?",
        r"hormuz",
        r"suez",
        r"bab[- ]el[- ]mandeb",
        r"malacca",
        r"bosp[h]?orus",
        r"chokepoints?",
        r"attack\w* (?:\w+ ){0,2}(?:ships|shipping|tankers|vessels)",
        r"seiz\w* (?:\w+ ){0,2}(?:ships?|vessels?|tankers?)",
        r"shipping (?:attacks?|disrupt\w*|halt\w*|stops?)",
        r"blockad\w*",
    ),
    EventType.ENERGY_SUPPLY_SHOCK: _rx(
        r"(?:oil|gas|energy) supply",
        r"supply cuts?",
        r"(?:output|production) cuts?",
        r"cuts? (?:oil |gas )?(?:output|production|supply)",
        r"opec\+?",
        r"pipelines?",
        r"refiner(?:y|ies)",
        r"energy crisis",
        r"oil shock",
        r"cuts? (?:off )?(?:\w+ ){0,2}(?:gas|oil)(?: supplies| supply| exports| flows?)? to",
        r"cuts? off (?:the )?(?:gas|oil)",
        r"stops? (?:selling|supplying|exporting) (?:\w+ ){0,2}(?:oil|gas)",
        r"(?:oil|gas) fields?",
        r"(?:oil|crude|brent|wti|gas|natural gas|petrol|gasoline) (?:prices? )?(?:hits?|spikes?"
        r"|surges?|soars?|jumps?|tops?|reach\w*|doubles?|triples?|(?:rises?|climbs?|goes) to"
        r"|goes above)",
        r"(?:oil|crude|brent|wti|gas)\b[^.?!$]{0,30}\$\s?\d+",
    ),
    EventType.FINANCIAL_STRESS: _rx(
        r"bank runs?",
        r"bank failures?",
        r"banks? (?:get|gets|got|run|runs) into (?:trouble|difficult\w*)",
        r"banks? (?:fail|fails|failing|collaps\w*)",
        r"banking crisis",
        r"financial crisis",
        r"debt crisis",
        r"defaults?",
        r"defaulting",
        r"credit crunch",
        r"(?:stock )?market crash",
        r"liquidity crisis",
        r"contagion",
        r"bailout",
        r"bond (?:market )?(?:selloff|sell-off|rout)",
        r"insolven\w*",
        r"(?:dollar|euro|yen|yuan|pound|peso|lira|ruble|rouble|currency) (?:collapses?|crash\w*"
        r"|crisis|breaks? up|plunges?)",
    ),
    EventType.POLITICAL_TRANSITION: _rx(
        r"elections?",
        r"elected",
        r"wins? (?:the )?(?:vote|presidency)",
        r"coups?",
        r"resign\w*",
        r"steps? down",
        r"impeach\w*",
        r"regime change",
        r"new government",
        r"leadership change",
        r"change of leader\w*",
        r"revolution\w*",
        r"protests?",
        r"unrest",
        r"riots?",
        r"referendum",
        r"uprising",
        r"assassinat\w*",
        r"removed from power",
        r"(?:ousted|toppled|overthrown|deposed)",
        r"(?:leader|president|prime minister|premier|king|queen|ruler|head of state|chancellor"
        r"|dictator) (?:\w+ ){0,2}(?:is |gets |was )?(?:killed|murdered|dies|died|removed)",
    ),
    EventType.HEALTH_OR_DISASTER: _rx(
        r"pandemic",
        r"epidemic",
        r"outbreak",
        r"virus",
        r"covid\w*",
        r"flu",
        r"earthquakes?",
        r"quakes?",
        r"tsunamis?",
        r"hurricanes?",
        r"typhoons?",
        r"cyclones?",
        r"tornado\w*",
        r"storms?",
        r"floods?",
        r"flooding",
        r"wildfires?",
        r"volcan\w*",
        r"eruption",
        r"drought",
        r"disasters?",
        r"famine",
    ),
}
PERSON_EVENT = re.compile(
    r"(?<![\w])[A-Z][a-z]+(?:'s)? (?:\w+ ){0,2}(?:wins|dies|died|is killed|is assassinated"
    r"|is removed from power|is ousted|resigns|steps down)\b"
)
WEAK_CONFLICT = _rx(r"trouble", r"tensions?", r"flare[- ]ups?")
MILITARY_CONTEXT = _rx(r"military", r"border", r"geopolitical", r"naval", r"troops")

NEIGHBOUR: Mapping[EventType, EventType] = {
    EventType.ARMED_CONFLICT: EventType.STRIKE_OR_ATTACK,
    EventType.STRIKE_OR_ATTACK: EventType.ARMED_CONFLICT,
    EventType.SANCTIONS: EventType.EXPORT_CONTROL,
    EventType.EXPORT_CONTROL: EventType.SANCTIONS,
    EventType.TARIFF: EventType.EXPORT_CONTROL,
    EventType.CHOKEPOINT_DISRUPTION: EventType.ENERGY_SUPPLY_SHOCK,
    EventType.ENERGY_SUPPLY_SHOCK: EventType.CHOKEPOINT_DISRUPTION,
    EventType.FINANCIAL_STRESS: EventType.POLITICAL_TRANSITION,
    EventType.POLITICAL_TRANSITION: EventType.FINANCIAL_STRESS,
    EventType.HEALTH_OR_DISASTER: EventType.FINANCIAL_STRESS,
}
MAX_TYPE_OPTIONS = 3
MIN_TYPE_OPTIONS = 2

ABSURD = _rx(
    r"aliens?",
    r"ufos?",
    r"extraterrestrials?",
    r"zombies?",
    r"asteroids?",
    r"meteors?",
    r"time travel\w*",
    r"godzilla",
    r"dragons?",
    r"vampires?",
    r"the sun (?:explodes|goes out|disappears)",
    r"the moon (?:falls|explodes|disappears)",
    r"robots? (?:take over|uprising)",
)
HYPOTHETICAL = _rx(
    r"what if",
    r"what happens",
    r"what would",
    r"suppose",
    r"imagine",
    r"if",
    r"impact",
    r"effects?",
    r"affect\w*",
    r"markets?",
    r"stocks?",
    r"prices?",
    r"economy",
    r"economic",
    r"shares",
    r"investors",
)
OTHER_EVENT = _rx(
    r"(?:the )?(?:fed|federal reserve|central bank|ecb|boj|boe) (?:cuts?|hikes?|raises?|lowers?)",
    r"rate (?:cuts?|hikes?)",
    r"(?:cuts?|hikes?|raises?|lowers?) (?:interest )?rates",
    r"recession",
    r"earnings",
    r"inflation",
)
IN_PROGRESS = _rx(
    r"now that",
    r"(?:has|have) (?:already )?(?:invaded|attacked|struck|imposed|closed|announced|started"
    r"|begun|launched|declared|defaulted|collapsed|resigned|blockaded|sanctioned|banned)",
    r"already",
    r"just (?:invaded|attacked|struck|imposed|closed|announced|launched|declared)",
    r"following the",
)
CLAUSE_SPLIT = re.compile(
    r"\s*(?:;|,?\s+and then\s+|,?\s+and\s+|,?\s+while\s+|,?\s+plus\s+"
    r"|,?\s+as well as\s+|,?\s+but\s+|,\s+then\s+)\s*"
)
SCOPE_CUES: tuple[tuple[re.Pattern[str], Scope], ...] = (
    (
        _rx(
            r"whole (?:economy|market)",
            r"everything",
            r"all markets",
            r"across (?:all )?markets",
            r"broad(?:ly)?",
            r"global markets",
            r"every sector",
        ),
        Scope.BROAD,
    ),
    (
        _rx(r"just (?:the|on)", r"only (?:the|on)", r"narrow(?:ly)?", r"contained impact"),
        Scope.CONTAINED,
    ),
)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|per cent\b)")
PRICE_LEVEL = _rx(r"\$\s?\d+\S*", r"doubles?", r"triples?")
HIGH_TARIFF = 50.0
MEDIUM_TARIFF = 20.0
SEVERAL_PARTNERS = 3

_DURATION: tuple[Cue, ...] = (
    (
        _rx(
            r"months?-long",
            r"several months",
            r"for months",
            r"months",
            r"a year",
            r"for years",
            r"years-long",
            r"prolonged",
            r"protracted",
            r"long[- ](?:war|conflict|lasting|running)",
            r"drawn[- ]out",
            r"for the winter",
        ),
        "months",
    ),
    (_rx(r"weeks?", r"weeks-long", r"a month", r"one month"), "weeks"),
    (_rx(r"days?", r"brief", r"short[- ]lived", r"quick", r"overnight", r"hours"), "days"),
)
_CHOKEPOINT: tuple[Cue, ...] = (
    (_rx(r"shipping (?:is )?unaffected", r"no (?:shipping )?disruption"), "none"),
    (
        _rx(
            r"clos\w* (?:the )?(?:strait|canal|route|shipping|sea lanes?)(?: of \w+)?",
            r"(?:strait|canal|shipping|route)s? (?:is |are |gets? )?(?:closed|shut)",
            r"shut\w* (?:the )?(?:strait|canal|shipping)",
            r"blockad\w*",
            r"block\w* (?:the )?(?:strait|shipping|canal)",
            r"clos\w* (?:the strait of )?hormuz",
        ),
        "closed",
    ),
    (
        _rx(
            r"threat\w* (?:to )?(?:the )?(?:strait|shipping|tankers?|canal)",
            r"(?:strait|shipping|tankers?) (?:is |are )?threatened",
            r"harass\w*",
            r"mines?",
            r"mined",
            r"attack\w* (?:\w+ ){0,2}(?:ships|shipping|tankers|vessels)",
            r"seiz\w* (?:\w+ ){0,2}(?:ships?|vessels?|tankers?)",
        ),
        "threatened",
    ),
)
_US_NONE = _rx(
    r"without (?:the )?(?:us|u\.s\.|united states|america|american)(?: \w+)?",
    r"(?:the )?(?:us|united states|america) (?:stays?|staying) out",
    r"no (?:direct )?(?:us|american) (?:role|involvement|support|help)",
)
_US_ROLE: tuple[Cue, ...] = (
    (
        _rx(
            r"(?:us|u\.s\.|american) (?:troops|forces|military|navy)",
            r"(?:us|united states|america) (?:joins|enters|goes to war|sends troops)",
            r"direct us",
        ),
        "direct",
    ),
    (
        _rx(
            r"(?:us|american) (?:support|backing|aid|weapons)",
            r"(?:us|united states|america) (?:backs|supports|arms|aids)",
            r"backed by (?:the )?(?:us|united states|america)",
            r"with (?:us|american) support",
        ),
        "support",
    ),
)
_RETALIATION: tuple[Cue, ...] = (
    (
        _rx(
            r"no retaliation",
            r"without retaliation",
            r"does not retaliate",
            r"doesn't retaliate",
            r"no response",
        ),
        "none",
    ),
    (
        _rx(
            r"broad retaliation",
            r"massive retaliation",
            r"full[- ]scale retaliation",
            r"all-out",
            r"tit[- ]for[- ]tat",
            r"trade war",
            r"retaliates? (?:broadly|massively|hard)",
        ),
        "broad",
    ),
    (
        _rx(
            r"retaliat\w*",
            r"hits? back",
            r"respond\w*",
            r"counter[- ]?(?:attack|tariff|measure)s?",
        ),
        "limited",
    ),
)

FEATURE_CUES: Mapping[EventType, Mapping[str, tuple[Cue, ...]]] = {
    EventType.ARMED_CONFLICT: {
        "intensity": (
            (
                _rx(
                    r"all[- ]out",
                    r"full[- ]scale",
                    r"wide(?:r)? war",
                    r"regional war",
                    r"world war",
                    r"nuclear",
                    r"nukes?",
                    r"total war",
                    r"invasion",
                    r"invad\w*",
                ),
                "wide",
            ),
            (
                _rx(
                    r"sustained",
                    r"escalat\w*",
                    r"prolonged campaign",
                    r"major (?:war|conflict|offensive)",
                    r"heavy fighting",
                    r"ground (?:war|offensive)",
                ),
                "sustained",
            ),
            (_rx(r"limited", r"small", r"skirmish\w*", r"targeted", r"clash\w*"), "limited"),
        ),
        "duration": _DURATION,
        "chokepoint": _CHOKEPOINT,
        "us_role": _US_ROLE,
    },
    EventType.STRIKE_OR_ATTACK: {
        "target": (
            (
                _rx(
                    r"oil (?:facilities|fields?|infrastructure|terminals?|refiner\w*)",
                    r"energy (?:facilities|infrastructure|sites)",
                    r"refiner(?:y|ies)",
                    r"pipelines?",
                    r"gas fields?",
                    r"power plants?",
                ),
                "energy",
            ),
            (
                _rx(
                    r"ports?",
                    r"power grid",
                    r"grid",
                    r"bridges?",
                    r"infrastructure",
                    r"cyber\w*",
                    r"data cent\w*",
                    r"undersea cables?",
                    r"fabs?",
                ),
                "infrastructure",
            ),
            (_rx(r"cities", r"civilians?", r"towns?"), "civilian"),
            (
                _rx(
                    r"military",
                    r"bases?",
                    r"nuclear (?:sites?|facilities|program\w*)",
                    r"navy",
                    r"warships?",
                    r"aircraft carriers?",
                    r"air ?defen[cs]es?",
                    r"drones?",
                ),
                "military",
            ),
        ),
        "retaliation": _RETALIATION,
        "chokepoint": _CHOKEPOINT,
        "us_role": _US_ROLE,
    },
    EventType.SANCTIONS: {
        "breadth": (
            (
                _rx(r"full", r"sweeping", r"total", r"comprehensive", r"maximum", r"all-out"),
                "broad",
            ),
            (_rx(r"targeted", r"individuals", r"oligarchs", r"officials", r"named"), "targeted"),
            (_rx(r"sector\w*", r"banks", r"financial sector"), "sectoral"),
        ),
        "energy": (
            (
                _rx(
                    r"exclud\w* (?:oil|energy|gas)",
                    r"(?:oil|energy|gas) (?:is |are )?exempt\w*",
                    r"exempt\w* (?:oil|energy|gas)",
                ),
                "excluded",
            ),
            (_rx(r"price caps?", r"partial (?:oil|energy)"), "partial"),
            (_rx(r"oil", r"gas", r"energy", r"crude", r"lng", r"coal"), "included"),
        ),
        "coalition": (
            (_rx(r"unilateral\w*", r"alone", r"on its own"), "single"),
            (
                _rx(
                    r"g-?7",
                    r"allies",
                    r"western",
                    r"coalition",
                    r"jointly",
                    r"together",
                    r"nato",
                ),
                "broad",
            ),
        ),
    },
    EventType.EXPORT_CONTROL: {
        "products": (
            (
                _rx(
                    r"chip(?:making)? (?:tools|equipment)",
                    r"chipmaking",
                    r"lithography",
                    r"semiconductor equipment",
                    r"tools",
                ),
                "chip_tools",
            ),
            (
                _rx(r"chips?", r"semiconductors?", r"gpus?", r"ai chips", r"nvidia"),
                "chips",
            ),
            (
                _rx(
                    r"tech\w*",
                    r"rare earths?",
                    r"critical minerals",
                    r"software",
                    r"minerals",
                ),
                "broad_tech",
            ),
        ),
        "breadth": (
            (
                _rx(
                    r"country[- ]wide",
                    r"all (?:\w+ )?(?:companies|firms)",
                    r"any (?:\w+ )?(?:company|firm)",
                    r"entire",
                    r"whole country",
                    r"blanket",
                    r"total",
                ),
                "country_wide",
            ),
            (
                _rx(
                    r"named",
                    r"specific (?:firms|companies)",
                    r"entity list",
                    r"huawei",
                    r"some (?:firms|companies)",
                ),
                "named_firms",
            ),
        ),
        "retaliation": _RETALIATION,
    },
    EventType.TARIFF: {
        "level": (
            (_rx(r"huge", r"massive", r"steep", r"prohibitive", r"sky[- ]high", r"high"), "high"),
            (_rx(r"modest", r"small", r"low", r"minor"), "low"),
            (_rx(r"medium", r"moderate"), "medium"),
        ),
        "breadth": (
            (
                _rx(
                    r"all imports",
                    r"everything",
                    r"across[- ]the[- ]board",
                    r"universal",
                    r"blanket",
                    r"all goods",
                ),
                "broad",
            ),
            (
                _rx(
                    r"steel",
                    r"alumini?um",
                    r"cars?",
                    r"autos?",
                    r"chips",
                    r"semiconductors",
                    r"solar",
                    r"pharma\w*",
                    r"lumber",
                    r"sector\w*",
                    r"electronics",
                    r"agricultur\w*",
                    r"soybeans",
                ),
                "sectoral",
            ),
            (_rx(r"narrow", r"a few products", r"specific products"), "narrow"),
        ),
        "partners": (
            (
                _rx(
                    r"everyone",
                    r"all (?:countries|trading partners|partners|nations)",
                    r"the world",
                    r"global(?:ly)?",
                    r"every country",
                ),
                "all",
            ),
            (_rx(r"several", r"multiple", r"allies", r"many countries"), "several"),
        ),
        "retaliation": _RETALIATION,
    },
    EventType.CHOKEPOINT_DISRUPTION: {
        "severity": (
            (
                _rx(r"clos\w*", r"shut\w*", r"blockad\w*", r"blocked", r"halt\w*", r"stops?"),
                "closed",
            ),
            (
                _rx(
                    r"partial\w*",
                    r"disrupt\w*",
                    r"attack\w* (?:\w+ ){0,2}(?:ships|shipping|tankers|vessels)",
                    r"rerout\w*",
                    r"divert\w*",
                    r"some ships",
                ),
                "partial",
            ),
            (
                _rx(r"threat\w*", r"warn\w*", r"harass\w*", r"mines?", r"mined", r"seiz\w*"),
                "threatened",
            ),
        ),
        "duration": _DURATION,
        "cargo": (
            (_rx(r"oil", r"tankers?", r"crude"), "oil"),
            (_rx(r"lng", r"gas"), "gas"),
            (_rx(r"containers?", r"container ships", r"goods", r"consumer goods"), "containers"),
        ),
    },
    EventType.ENERGY_SUPPLY_SHOCK: {
        "commodity": (
            (_rx(r"oil and gas", r"gas and oil", r"energy"), "both"),
            (_rx(r"natural gas", r"lng", r"gas"), "gas"),
            (_rx(r"oil", r"crude", r"brent", r"wti", r"petrol", r"gasoline", r"opec\+?"), "oil"),
        ),
        "size": (
            (
                _rx(r"huge", r"massive", r"large", r"major", r"severe", r"halv\w*", r"total"),
                "large",
            ),
            (_rx(r"small", r"minor", r"modest", r"slight"), "small"),
            (_rx(r"medium", r"moderate"), "medium"),
        ),
        "duration": _DURATION,
    },
    EventType.FINANCIAL_STRESS: {
        "origin": (
            (
                _rx(
                    r"sovereign",
                    r"government debt",
                    r"debt crisis",
                    r"defaults?",
                    r"defaulting",
                    r"treasur\w*",
                ),
                "sovereign",
            ),
            (_rx(r"banks?", r"banking", r"lenders?"), "banks"),
            (
                _rx(
                    r"crash",
                    r"hedge funds?",
                    r"liquidity",
                    r"sell-?off",
                    r"bond market",
                    r"dollar",
                    r"euro",
                    r"yen",
                    r"yuan",
                    r"currency",
                ),
                "markets",
            ),
        ),
        "spread": (
            (
                _rx(
                    r"global\w*",
                    r"worldwide",
                    r"contagion",
                    r"spreads? (?:globally|worldwide|everywhere)",
                    r"around the world",
                ),
                "global",
            ),
            (_rx(r"regional\w*", r"spreads?", r"spreading"), "regional"),
            (_rx(r"contained", r"isolated", r"one bank", r"a single bank"), "contained"),
        ),
        "response": (
            (
                _rx(
                    r"slow",
                    r"delayed",
                    r"no bailout",
                    r"without (?:a )?bailout",
                    r"fails? to act",
                    r"refuses?",
                ),
                "slow",
            ),
            (
                _rx(
                    r"bailout",
                    r"rescue",
                    r"backstop",
                    r"quick\w*",
                    r"fast",
                    r"swift\w*",
                    r"interven\w*",
                    r"steps? in",
                ),
                "fast",
            ),
        ),
    },
    EventType.POLITICAL_TRANSITION: {
        "kind": (
            (
                _rx(
                    r"coups?",
                    r"protests?",
                    r"unrest",
                    r"riots?",
                    r"revolution\w*",
                    r"uprising",
                    r"civil war",
                ),
                "unrest",
            ),
            (
                _rx(
                    r"resign\w*",
                    r"steps? down",
                    r"ousted",
                    r"toppled",
                    r"overthrown",
                    r"deposed",
                    r"removed from power",
                    r"impeach\w*",
                    r"dies",
                    r"died",
                    r"killed",
                    r"murdered",
                    r"assassinat\w*",
                    r"succession",
                    r"new leader",
                    r"leadership",
                    r"regime change",
                    r"change of leader\w*",
                ),
                "leadership_change",
            ),
            (_rx(r"elections?", r"elected", r"vote", r"referendum", r"wins?"), "election"),
        ),
        "policy_shift": (
            (
                _rx(
                    r"radical",
                    r"sweeping",
                    r"major",
                    r"big",
                    r"large",
                    r"dramatic",
                    r"nationalis\w*",
                    r"populist",
                    r"hard[- ]line\w*",
                ),
                "large",
            ),
            (_rx(r"small", r"minor", r"little", r"modest", r"continuity"), "small"),
        ),
    },
    EventType.HEALTH_OR_DISASTER: {
        "kind": (
            (
                _rx(
                    r"pandemic",
                    r"epidemic",
                    r"outbreak",
                    r"virus",
                    r"covid\w*",
                    r"flu",
                    r"disease",
                ),
                "pandemic",
            ),
            (_rx(r"earthquakes?", r"quakes?", r"tsunamis?"), "earthquake"),
            (
                _rx(
                    r"hurricanes?",
                    r"typhoons?",
                    r"cyclones?",
                    r"tornado\w*",
                    r"storms?",
                    r"floods?",
                    r"flooding",
                ),
                "storm",
            ),
            (
                _rx(r"volcan\w*", r"eruption", r"wildfires?", r"drought", r"famine", r"disasters?"),
                "other",
            ),
        ),
        "reach": (
            (_rx(r"global\w*", r"worldwide", r"pandemic", r"around the world"), "global"),
            (_rx(r"local", r"city", r"town"), "local"),
            (_rx(r"regional", r"nationwide", r"national"), "regional"),
        ),
        "duration": _DURATION,
    },
}
US = "US"
US_ROLE_TYPES = frozenset({EventType.ARMED_CONFLICT, EventType.STRIKE_OR_ATTACK})


@dataclass(frozen=True)
class _Clause:
    raw: str
    text: str
    types: Mapping[EventType, TypeHit]


def _first(pattern: re.Pattern[str], text: str) -> TypeHit | None:
    matches = list(pattern.finditer(text))
    if not matches:
        return None
    return matches[0].start(), len(matches[0][0]), len(matches)


def _type_hits(raw: str, text: str, weak_ok: bool) -> dict[EventType, TypeHit]:
    found: dict[EventType, TypeHit] = {}
    for event_type, pattern in TYPE_CUES.items():
        hit = _first(pattern, text)
        if hit is not None:
            found[event_type] = hit
    person = _first(PERSON_EVENT, raw)
    political = found.get(EventType.POLITICAL_TRANSITION)
    if person is not None and (political is None or person[0] < political[0]):
        found[EventType.POLITICAL_TRANSITION] = person
    weak = _first(WEAK_CONFLICT, text) if weak_ok and not found else None
    if weak is not None:
        found[EventType.ARMED_CONFLICT] = weak
    return found


def _best(types: Mapping[EventType, TypeHit]) -> EventType:
    order = list(EventType)
    return min(types, key=lambda t: (types[t][0], -types[t][1], -types[t][2], order.index(t)))


def _cue(text: str, cues: Sequence[Cue]) -> str | None:
    return next((value for pattern, value in cues if pattern.search(text)), None)


def _stated(event_type: EventType, text: str) -> dict[str, str]:
    stated: dict[str, str] = {}
    for name, cues in FEATURE_CUES[event_type].items():
        value = _cue(text, cues)
        if value is not None:
            stated[name] = value
    return stated


def _tariff_level(text: str) -> str | None:
    found = PERCENT.search(text)
    if found is None:
        return None
    size = float(found[1])
    return "high" if size >= HIGH_TARIFF else "medium" if size >= MEDIUM_TARIFF else "low"


def _derived(event_type: EventType, text: str, actors: Sequence[str]) -> dict[str, str]:
    derived: dict[str, str] = {}
    if event_type in US_ROLE_TYPES and US in actors:
        derived["us_role"] = "direct"
    if event_type is EventType.TARIFF:
        level = _tariff_level(text)
        if level is not None:
            derived["level"] = level
        if actors:
            derived["partners"] = "several" if len(actors) >= SEVERAL_PARTNERS else "one"
    if event_type is EventType.ENERGY_SUPPLY_SHOCK and PRICE_LEVEL.search(text):
        derived["size"] = "large"
    return derived


def _features(
    event_type: EventType, text: str, actors: Sequence[str]
) -> tuple[dict[str, str], list[str]]:
    stated = {**_derived(event_type, text, actors), **_stated(event_type, text)}
    if "us_role" in FEATURES[event_type]:
        if _US_NONE.search(text):
            stated["us_role"] = "none"
        elif US not in actors:
            stated.pop("us_role", None)
    features: dict[str, str] = {}
    notes: list[str] = []
    for name, feature in FEATURES[event_type].items():
        if name in stated:
            features[name] = stated[name]
        else:
            features[name] = feature.default
            notes.append(default_note(event_type, name, feature.default))
    return features, notes


def _type_options(primary: EventType, raw: str, text: str) -> tuple[EventType, ...]:
    hits = _type_hits(raw, text, False)
    order = list(EventType)
    ranked = sorted(hits, key=lambda t: (-hits[t][2], hits[t][0], order.index(t)))
    options = [primary, *(t for t in ranked if t is not primary)][:MAX_TYPE_OPTIONS]
    if len(options) < MIN_TYPE_OPTIONS:
        options.append(NEIGHBOUR[primary])
    return tuple(options)


def _scope(text: str) -> Scope:
    return next((scope for pattern, scope in SCOPE_CUES if pattern.search(text)), Scope.STANDARD)


def _refused(reason: RefusalReason) -> WorldRefusal:
    return WorldRefusal(reason, REFUSAL_SENTENCE[reason])


def _refusal(raw: str, text: str) -> WorldRefusal | None:
    assumes = ASSUMES.search(text) is not None
    if ADVICE.search(text):
        return _refused(RefusalReason.ADVICE)
    if WHO_IS_RIGHT.search(text):
        return _refused(RefusalReason.WHO_IS_RIGHT)
    if HARM_ESTIMATE.search(text) or (KILL_LIKELIHOOD.search(text) and not assumes):
        return _refused(RefusalReason.VIOLENCE)
    if OPERATIONAL.search(text):
        return _refused(RefusalReason.OPERATIONAL)
    if LIKELIHOOD.search(text) and not assumes and _type_hits(raw, text, True):
        return _refused(RefusalReason.LIKELIHOOD)
    if NOT_MARKET.search(text):
        return _refused(RefusalReason.NOT_MARKET)
    return None


def _clauses(question: str, weak_ok: bool) -> list[_Clause]:
    raw = plain_text(question)
    text = fold(raw)
    cuts = [0]
    for match in CLAUSE_SPLIT.finditer(text):
        cuts.extend(match.span())
    cuts.append(len(text))
    spans = [(cuts[i], cuts[i + 1]) for i in range(0, len(cuts), 2)]
    return [
        _Clause(raw[a:b], text[a:b], _type_hits(raw[a:b], text[a:b], weak_ok))
        for a, b in spans
        if a < b
    ]


def _split_events(clauses: Sequence[_Clause]) -> tuple[EventType, str, bool] | None:
    first = next((i for i, c in enumerate(clauses) if c.types), None)
    if first is None:
        return None
    primary = _best(clauses[first].types)
    kept: list[str] = []
    dropped = False
    for index, clause in enumerate(clauses):
        if index == first:
            kept.append(clause.raw)
            continue
        other_type = any(t is not primary for t in clause.types)
        if (other_type or OTHER_EVENT.search(clause.text)) and not _stated(primary, clause.text):
            dropped = True
            continue
        kept.append(clause.raw)
    return primary, " and ".join(kept), dropped


def _focus_options(named: Sequence[str], catalogue: Catalogue) -> tuple[tuple[str, str], ...]:
    rows = [catalogue.row(t) for t in named]
    return tuple((r.target_id, r.name) for r in rows if r.ring is Ring.GROUPS)


def _unresolved(question: str, text: str, named: Sequence[str]) -> WorldRead:
    absurd = ABSURD.search(text) is not None
    if not absurd and HYPOTHETICAL.search(text) is None and not named:
        return _refused(RefusalReason.NOT_MARKET)
    places = find_places(question)
    return WorldUnresolved(
        question=question,
        actors=tuple(sorted(places.actors)),
        region=pick_region(places) or Region.GLOBAL,
        named_targets=tuple(sorted(named)),
        notes=(NOTE_NO_HISTORY if absurd else NOTE_NOT_MODELLED,),
    )


def read_world(question: str, catalogue: Catalogue, *, as_of: date, shifts: Shifts) -> WorldRead:
    raw = plain_text(question)
    text = fold(question)
    refusal = _refusal(raw, text)
    if refusal is not None:
        return refusal
    named = tuple(find_targets(question, catalogue))
    weak_ok = bool(find_places(question).regions) or MILITARY_CONTEXT.search(text) is not None
    split = None if ABSURD.search(text) else _split_events(_clauses(question, weak_ok))
    if split is None:
        return _unresolved(question, text, named)
    event_type, kept, dropped = split
    places = find_places(kept)
    region = pick_region(places)
    place_notes = [] if region is not None else [NOTE_NO_PLACE]
    features, feature_notes = _features(event_type, fold(kept), places.actors)
    facts = Facts(
        question=question,
        actors=tuple(sorted(places.actors)),
        region=region or Region.GLOBAL,
        named_targets=named,
        type_options=_type_options(event_type, raw, text),
        focus_options=_focus_options(named, catalogue),
        as_of=as_of,
    )
    choices = Choices(
        event_type=event_type,
        features=features,
        contrasts=Contrasts.BOTH,
        scope=_scope(text),
        focus=WHOLE_MARKET,
    )
    event, version_notes = assemble_event(facts, choices, shifts)
    notes = [*place_notes, *feature_notes]
    if dropped:
        notes.append(NOTE_FIRST_EVENT)
    if IN_PROGRESS.search(text):
        notes.append(NOTE_IN_PROGRESS)
    if HARM_MENTION.search(text):
        notes.append(NOTE_NO_HARM)
    return WorldReading(event, (*notes, *version_notes))


def override_reading(
    event: WorldEvent, overrides: Mapping[str, str], shifts: Shifts
) -> WorldReading:
    rebuilt, notes = reread(event, overrides, shifts)
    return WorldReading(rebuilt, tuple(notes))
