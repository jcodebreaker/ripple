from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from ripple_contracts.enums import AgentRole, AgentState
from ripple_research.backends.budget import AgentLimits, RunBudget
from ripple_research.roles import Effort

type ProgressSink = Callable[[AgentState, str], Awaitable[None]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]


@dataclass(frozen=True)
class ToolOutcome:
    text: str
    new_lead: bool
    is_error: bool = False
    cost_usd: float = 0.0


class ToolExecutor(Protocol):
    def specs(self) -> list[ToolSpec]: ...
    async def execute(self, name: str, arguments: dict[str, object]) -> ToolOutcome: ...


@dataclass(frozen=True)
class CallRequest[T: BaseModel]:
    key: str
    role: AgentRole
    model: str
    effort: Effort
    system: str
    user: str
    output_type: type[T]
    limits: AgentLimits
    max_tokens: int
    tools: ToolExecutor | None = None
    run_budget: RunBudget | None = None
    fallbacks: bool = True


@dataclass(frozen=True)
class CallResult[T: BaseModel]:
    output: T
    model: str
    cost_usd: float = 0.0
    searches: int = 0
    stop_reason: str | None = None
    served_model: str | None = None


class LLMBackend(Protocol):
    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]: ...

    async def aclose(self) -> None: ...
