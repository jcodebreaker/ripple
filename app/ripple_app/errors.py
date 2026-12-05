from ripple_contracts.errors import RippleError


class ApiError(RippleError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RunLimitError(ApiError):
    def __init__(self, limit: int) -> None:
        super().__init__(429, "too_many_runs", f"At most {limit} questions can run at once.")


class ContainerError(RippleError):
    pass
