from ripple_contracts.errors import (
    BudgetExceeded,
    ExternalSourceError,
    NotFoundError,
    RippleError,
    ValidationFailed,
)


class UnsupportedQuestionError(ValidationFailed):
    pass


class InvalidSlotError(ValidationFailed):
    pass


class FixtureKeyMissingError(NotFoundError):
    pass


class FixtureInvalidError(ValidationFailed):
    pass


class AgentFailedError(ExternalSourceError):
    pass


class AgentRefusedError(AgentFailedError):
    pass


class AgentTruncatedError(AgentFailedError):
    pass


class CallOverBudgetError(AgentFailedError):
    pass


class UrlNotAllowedError(ExternalSourceError):
    pass


class SearchFailedError(ExternalSourceError):
    def __init__(
        self, provider: str, reason: str, measured_usd: float = 0.0, held_usd: float = 0.0
    ) -> None:
        super().__init__(f"{provider} search failed: {reason}")
        self.provider = provider
        self.measured_usd = measured_usd
        self.held_usd = held_usd

    @property
    def spent_usd(self) -> float:
        return self.measured_usd + self.held_usd


ERROR_CODES: tuple[tuple[type[RippleError], str], ...] = (
    (UnsupportedQuestionError, "unsupported_question"),
    (FixtureKeyMissingError, "fixture_key_missing"),
    (FixtureInvalidError, "fixture_invalid"),
    (AgentRefusedError, "agent_refused"),
    (CallOverBudgetError, "call_over_budget"),
    (AgentTruncatedError, "agent_truncated"),
    (AgentFailedError, "agent_failed"),
    (UrlNotAllowedError, "source_not_allowed"),
    (SearchFailedError, "search_failed"),
    (BudgetExceeded, "cost_cap_reached"),
    (NotFoundError, "not_found"),
    (ValidationFailed, "validation_failed"),
    (ExternalSourceError, "source_failed"),
)


def error_code(error: RippleError) -> str:
    for kind, code in ERROR_CODES:
        if isinstance(error, kind):
            return code
    return "research_error"
