from ripple_contracts.errors import RippleError, ValidationFailed


class EngineError(RippleError):
    pass


class InvalidSpecError(EngineError, ValidationFailed):
    pass


class NoAnalogueError(InvalidSpecError):
    pass
