from ripple_contracts.errors import NotFoundError, ValidationFailed


class UnknownValueError(NotFoundError):
    pass


class MalformedValueIdError(ValidationFailed):
    pass
