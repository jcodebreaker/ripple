from ripple_contracts.errors import NotFoundError, RippleError, ValidationFailed


class EngineError(RippleError):
    pass


class InvalidSpecError(EngineError, ValidationFailed):
    pass


class UnknownValueError(EngineError, NotFoundError):
    pass


class MalformedValueIdError(EngineError, ValidationFailed):
    pass
