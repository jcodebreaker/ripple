class RippleError(Exception):
    pass


class NotFoundError(RippleError):
    pass


class ValidationFailed(RippleError):
    pass


class ExternalSourceError(RippleError):
    pass


class BudgetExceeded(RippleError):
    pass
