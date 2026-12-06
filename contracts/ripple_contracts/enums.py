from enum import StrEnum


class ShockClass(StrEnum):
    CUSTOMER_SPEND_CUT = "customer_spend_cut"
    KEY_PERSON_DEPARTURE = "key_person_departure"


class EdgeType(StrEnum):
    SUPPLIER = "supplier"
    CUSTOMER = "customer"
    RIVAL = "rival"


class ExposureKind(StrEnum):
    REV_SHARE = "rev_share"
    COGS_SHARE = "cogs_share"
    OVERLAP_SCORE = "overlap_score"


class ExposureBasis(StrEnum):
    DISCLOSED = "disclosed"
    DERIVED = "derived"
    CLASS_PRIOR = "class_prior"


class LagClass(StrEnum):
    IMMEDIATE = "immediate"
    NEXT_SESSION = "next_session"
    DRIFT = "drift"


class SourceTier(StrEnum):
    FILING = "filing"
    COMPANY_IR = "company_ir"
    VENDOR = "vendor"
    NEWS = "news"
    INFERENCE = "inference"
    HUMAN = "human"
    OFFICIAL = "official"


class ReviewStatus(StrEnum):
    AUTO = "auto"
    HUMAN_VERIFIED = "human_verified"
    DISPUTED = "disputed"


class VerifierResult(StrEnum):
    EXACT = "exact"
    PARTIAL = "partial"
    FAILED = "failed"


class SlotKind(StrEnum):
    EDGE_EXPOSURE = "edge_exposure"
    EDGE_EXISTS = "edge_exists"
    EDGE_SIGN = "edge_sign"
    PRICED_IN = "priced_in"
    SHOCK_MAGNITUDE = "shock_magnitude"
    ANALOGUE_SET = "analogue_set"
    PLAYER_POLICY = "player_policy"
    PROFILE_SEGMENT = "profile_segment"
    PROFILE_GEO = "profile_geo"
    PROFILE_COUNTERPARTY = "profile_counterparty"
    PROFILE_PRODUCT = "profile_product"
    PROFILE_SECTOR = "profile_sector"
    PROFILE_STRUCTURE = "profile_structure"
    PROFILE_ALIAS = "profile_alias"
    PROFILE_PERSON = "profile_person"
    EDGE_REACH = "edge_reach"
    EDGE_GAIN = "edge_gain"
    THEME_GAIN = "theme_gain"


class SlotStatus(StrEnum):
    KB = "kb"
    OPEN = "open"
    RESEARCHING = "researching"
    FILLED = "filled"
    UNFILLED = "unfilled"


class DistKind(StrEnum):
    POINT = "point"
    BETA = "beta"
    BERNOULLI = "bernoulli"
    NORMAL = "normal"
    LOGNORMAL = "lognormal"
    STUDENT_T = "student_t"


class Stage(StrEnum):
    V0 = "v0"
    V1 = "v1"
    FINAL = "final"


class ResearchMode(StrEnum):
    LIVE = "live"
    OFFLINE = "offline"


class Calendar(StrEnum):
    US = "US"
    TW = "TW"
    KR = "KR"
    JP = "JP"


class RoleClass(StrEnum):
    CLOUD_BUYER = "cloud_buyer"
    DEVICE_MAKER = "device_maker"
    CHIP_DESIGNER = "chip_designer"
    FOUNDRY = "foundry"
    MEMORY = "memory"
    EQUIPMENT = "equipment"
    PACKAGING = "packaging"
    SERVER_MAKER = "server_maker"
    NETWORKING = "networking"
    POWER_COOLING = "power_cooling"
    COMPONENTS = "components"


class IvSource(StrEnum):
    PROXY_EWMA_REALISED = "proxy_ewma_realised"
    OPTIONS = "options"


class ParamSource(StrEnum):
    FITTED = "fitted"
    PRIOR = "prior"


class Onset(StrEnum):
    SUDDEN = "sudden"
    PLANNED = "planned"


class Successor(StrEnum):
    INSIDER = "insider"
    OUTSIDER = "outsider"
    UNNAMED = "unnamed"


class SeverityBucket(StrEnum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class PolicySource(StrEnum):
    BASE_RATE = "base_rate"
    BLEND = "blend"


class TimelineKind(StrEnum):
    SHOCK = "SHOCK"
    MARKET = "MARKET"
    AGENT = "AGENT"
    SIGNAL = "SIGNAL"


class GridKind(StrEnum):
    INTRADAY = "intraday"
    CLOSE = "close"


class TimingConfidence(StrEnum):
    FITTED = "fitted"
    PRIOR = "prior"


class AgentRole(StrEnum):
    STRUCTURER = "structurer"
    PLANNER = "planner"
    LINK_RESEARCHER = "link_researcher"
    ANALOGUE_RESEARCHER = "analogue_researcher"
    PLAYER_PROFILER = "player_profiler"
    EXTRACTOR = "extractor"
    LINK_JUDGE = "link_judge"
    EVENT_SCOUT = "event_scout"
    CHANNEL_RESEARCHER = "channel_researcher"
    CHANNEL_JUDGE = "channel_judge"


class AgentState(StrEnum):
    STARTED = "started"
    SEARCHING = "searching"
    READING = "reading"
    DONE = "done"
    STOPPED = "stopped"


class EdgeChange(StrEnum):
    CREATED = "created"
    CONFIRMED = "confirmed"
    REVISED = "revised"
    REJECTED = "rejected"


class DiffField(StrEnum):
    MEDIAN = "median"
    RANGE = "range"
    RANK = "rank"


class ClaimUnit(StrEnum):
    FRACTION = "fraction"
    USD = "usd"
    COUNT = "count"
    TEXT = "text"


class EventWindow(StrEnum):
    REACTION_1 = "reaction_1"
    DRIFT_2_21 = "drift_2_21"


class EventSeries(StrEnum):
    FIRM = "firm"
    THEME = "theme"


class FactBasis(StrEnum):
    DISCLOSED = "disclosed"
    DERIVED = "derived"
    CURATED = "curated"


class AliasKind(StrEnum):
    LEGAL = "legal"
    SHORT = "short"
    BRAND = "brand"
    SEGMENT = "segment"
    SUBSIDIARY = "subsidiary"
    FORMER = "former"
    TICKER = "ticker"


class Freshness(StrEnum):
    FRESH = "fresh"
    AGEING = "ageing"
    STALE = "stale"


class GraphOp(StrEnum):
    CREATED = "created"
    VALUE_UPDATED = "value_updated"
    EXISTENCE_RAISED = "existence_raised"
    RESTATED = "restated"
    WEAKENED = "weakened"
    CLOSED = "closed"
    DISPUTED = "disputed"
    RESOLVED = "resolved"
    MIGRATED = "migrated"


class ChangeSubject(StrEnum):
    EDGE = "edge"
    FACT = "fact"


class ProfileState(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    NEVER_BUILT = "never_built"


class Window(StrEnum):
    FIRM_REACTION = "firm1"
    FIRM_DRIFT = "firm20"
    SECTOR_REACTION = "theme1"
    SECTOR_DRIFT = "theme20"


class Reach(StrEnum):
    NO = "no"
    UNLIKELY = "unlikely"
    POSSIBLE = "possible"
    YES = "yes"


class Direction(StrEnum):
    SAME = "same"
    OPPOSITE = "opposite"
    UNCLEAR = "unclear"


class Strength(StrEnum):
    MUCH_WEAKER = "much_weaker"
    WEAKER = "weaker"
    TYPICAL = "typical"
    STRONGER = "stronger"
    MUCH_STRONGER = "much_stronger"


class JudgedTiming(StrEnum):
    SAME_SESSION = "same_session"
    NEXT_SESSION = "next_session"
    GRADUAL = "gradual"


class JudgeConfidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Mechanism(StrEnum):
    DEMAND_VOLUME = "demand_volume"
    PRICING = "pricing"
    SUPPLY_CONSTRAINT = "supply_constraint"
    SHARE_SHIFT = "share_shift"
    READ_ACROSS = "read_across"
    FINANCING = "financing"
    NOT_AFFECTED = "not_affected"
    MIXED = "mixed"


class SectorCall(StrEnum):
    WITH_HUB = "with_hub"
    AGAINST_HUB = "against_hub"
    NONE = "none"


class SectorStrength(StrEnum):
    WEAKER = "weaker"
    TYPICAL = "typical"
    STRONGER = "stronger"


class JudgementFlag(StrEnum):
    CAUSE_UNKNOWN = "cause_unknown"
    JUDGE_FAILED = "judge_failed"
    JUDGE_MISSING = "judge_missing"
    JUDGE_TIMEOUT = "judge_timeout"
    JUDGE_BUDGET = "judge_budget"
    NO_RECORDING = "no_recording"
    BAD_CITATION = "bad_citation"
    UNGROUNDED = "ungrounded"
    AMPLIFICATION_UNGROUNDED = "amplification_ungrounded"
    FLIP_UNGROUNDED = "flip_ungrounded"
    RATIONALE_REPLACED = "rationale_replaced"
    NAMES_OTHER_COMPANY = "names_other_company"
    PAIR_CONFLICT = "pair_conflict"
    STRENGTH_RECENTRED = "strength_recentred"
    SAMPLES_DISAGREE = "samples_disagree"
    FROM_PARENT_RUN = "from_parent_run"
    CACHED = "cached"
    NOT_APPLIED = "not_applied"


class PackMode(StrEnum):
    HYPOTHETICAL = "hypothetical"
    HUB_DAY = "hub_day"
