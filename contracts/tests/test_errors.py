import pytest

from ripple_contracts.errors import (
    BudgetExceeded,
    ExternalSourceError,
    NotFoundError,
    RippleError,
    ValidationFailed,
)


@pytest.mark.parametrize(
    "error", [NotFoundError, ValidationFailed, ExternalSourceError, BudgetExceeded]
)
def test_errors_derive_from_ripple_error(error: type[RippleError]) -> None:
    with pytest.raises(RippleError):
        raise error("boom")
