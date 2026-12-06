from dataclasses import dataclass
from typing import Literal

from ripple_contracts.enums import AgentRole, SlotKind
from ripple_contracts.judgement import JudgeEffort

type Effort = Literal["low", "medium", "high"]

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"

MODEL_CUTOFFS = {OPUS: "2026-06", SONNET: "unknown", HAIKU: "unknown"}
FALLBACK_MODELS = frozenset({OPUS, SONNET})


@dataclass(frozen=True)
class RoleConfig:
    role: AgentRole
    model: str
    effort: Effort
    max_tokens: int
    max_output_tokens: int
    max_tool_calls: int
    deadline_s: float
    cost_budget_usd: float
    web_search: bool


REQUEST_MAX_TOKENS = 16_000
JUDGE_MAX_TOKENS = 12_000
JUDGE_DEADLINE_S = 120.0
JUDGE_CALL_BUDGET_USD = 0.40
JUDGE_SAMPLES = 3
JUDGE_BATCH_SIZE = 14
JUDGE_EFFORT: JudgeEffort = "medium"
ROLE_TABLE: dict[AgentRole, RoleConfig] = {
    AgentRole.STRUCTURER: RoleConfig(
        AgentRole.STRUCTURER, SONNET, "low", REQUEST_MAX_TOKENS, 16_000, 0, 30.0, 0.1, False
    ),
    AgentRole.PLANNER: RoleConfig(
        AgentRole.PLANNER, OPUS, "high", REQUEST_MAX_TOKENS, 24_000, 0, 60.0, 0.3, False
    ),
    AgentRole.LINK_RESEARCHER: RoleConfig(
        AgentRole.LINK_RESEARCHER,
        SONNET,
        "medium",
        REQUEST_MAX_TOKENS,
        48_000,
        8,
        60.0,
        0.40,
        False,
    ),
    AgentRole.ANALOGUE_RESEARCHER: RoleConfig(
        AgentRole.ANALOGUE_RESEARCHER,
        SONNET,
        "medium",
        REQUEST_MAX_TOKENS,
        48_000,
        6,
        60.0,
        0.40,
        True,
    ),
    AgentRole.PLAYER_PROFILER: RoleConfig(
        AgentRole.PLAYER_PROFILER,
        SONNET,
        "medium",
        REQUEST_MAX_TOKENS,
        24_000,
        3,
        45.0,
        0.30,
        False,
    ),
    AgentRole.EXTRACTOR: RoleConfig(
        AgentRole.EXTRACTOR, HAIKU, "low", REQUEST_MAX_TOKENS, 16_000, 0, 30.0, 0.05, False
    ),
    AgentRole.LINK_JUDGE: RoleConfig(
        AgentRole.LINK_JUDGE,
        OPUS,
        JUDGE_EFFORT,
        JUDGE_MAX_TOKENS,
        JUDGE_MAX_TOKENS,
        0,
        JUDGE_DEADLINE_S,
        JUDGE_CALL_BUDGET_USD,
        False,
    ),
}
JUDGE_ROLES = frozenset({AgentRole.LINK_JUDGE})

GAP_LINK_DEADLINE_S = 45.0
ROUND_DEADLINE_S = 90.0
MAX_ROUNDS = 2
MAX_EXTRACTION_WINDOWS = 30
EXTRACTION_CONCURRENCY = 6

ROUND_ONE_CAPS = {
    AgentRole.LINK_RESEARCHER: 2,
    AgentRole.ANALOGUE_RESEARCHER: 1,
    AgentRole.PLAYER_PROFILER: 1,
}
GAP_ROUND_CAPS = {AgentRole.LINK_RESEARCHER: 2}

OWNED_KINDS: dict[AgentRole, frozenset[SlotKind]] = {
    AgentRole.LINK_RESEARCHER: frozenset(
        {SlotKind.EDGE_EXPOSURE, SlotKind.EDGE_EXISTS, SlotKind.PRICED_IN}
    ),
    AgentRole.ANALOGUE_RESEARCHER: frozenset({SlotKind.ANALOGUE_SET}),
    AgentRole.PLAYER_PROFILER: frozenset({SlotKind.PLAYER_POLICY}),
}


def role_config(role: AgentRole) -> RoleConfig:
    return ROLE_TABLE[role]


def model_ids(judged: bool = False) -> dict[str, str]:
    return {
        str(role): config.model
        for role, config in ROLE_TABLE.items()
        if judged or role not in JUDGE_ROLES
    }


def model_cutoffs() -> dict[str, str]:
    return dict(sorted(MODEL_CUTOFFS.items()))


def max_agents() -> int:
    return sum(ROUND_ONE_CAPS.values())
