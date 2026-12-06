from ripple_contracts.errors import ExternalSourceError, RippleError, ValidationFailed


class DataError(RippleError):
    pass


class SeedInvalidError(ValidationFailed):
    pass


class SourceBlockedError(ExternalSourceError):
    pass


class InsufficientHistoryError(DataError):
    pass


class StorageError(ExternalSourceError):
    pass


class StorageConflictError(ValidationFailed):
    pass


class DisallowedUrlError(ExternalSourceError):
    pass


class StaleSpecError(ValidationFailed):
    pass
