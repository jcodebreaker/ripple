import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import anthropic
import httpx2
from anthropic.types.beta import BetaMessage

from ripple_research.backends.budget import RunBudget
from ripple_research.errors import AgentFailedError

RETRY_DELAY_S = 0.5
MAX_RETRY_WAIT_S = 60.0
RETRY_STATUSES = frozenset({408, 409, 429})
SERVER_ERROR = 500
MILLISECONDS = 1000.0
NEVER_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)
SETTLE_GRACE_S = 5.0
type Send = Callable[[], Awaitable[BetaMessage]]
type Price = Callable[[BetaMessage], tuple[float, int]]


@dataclass(frozen=True)
class Retry:
    attempts: int = 1
    delay_s: float = RETRY_DELAY_S
    grace_s: float = SETTLE_GRACE_S


def retryable(error: anthropic.APIError) -> bool:
    if isinstance(error, anthropic.APIStatusError):
        return error.status_code in RETRY_STATUSES or error.status_code >= SERVER_ERROR
    return isinstance(error, anthropic.APIConnectionError)


def never_sent(error: BaseException) -> bool:
    if not isinstance(error, anthropic.APIConnectionError):
        return False
    return isinstance(error.__cause__, NEVER_SENT)


def _header_seconds(error: anthropic.APIStatusError) -> float | None:
    for name, scale in (("retry-after-ms", MILLISECONDS), ("retry-after", 1.0)):
        raw = str(error.response.headers.get(name, ""))
        try:
            seconds = float(raw) / scale
        except ValueError:
            continue
        return seconds
    return None


def retry_delay(error: anthropic.APIError, retry: Retry, tried: int) -> float:
    backoff = retry.delay_s * 2.0 ** (tried - 1)
    if isinstance(error, anthropic.APIStatusError):
        asked = _header_seconds(error)
        if asked is not None:
            backoff = max(backoff, asked)
    return min(backoff, MAX_RETRY_WAIT_S)


def _held(error: BaseException, ceiling: float) -> float:
    sent = not isinstance(error, anthropic.APIStatusError) and not never_sent(error)
    return ceiling if sent else 0.0


async def _drain(inner: asyncio.Future[BetaMessage]) -> None:
    inner.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait({inner})


async def _settle_late(
    inner: asyncio.Future[BetaMessage],
    budget: RunBudget,
    ceiling: float,
    retry: Retry,
    price: Price | None,
) -> None:
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait({inner}, timeout=retry.grace_s)
    if not inner.done() or inner.cancelled():
        budget.release(ceiling, held=ceiling)
        await _drain(inner)
        return
    error = inner.exception()
    if error is not None:
        budget.release(ceiling, held=_held(error, ceiling))
    elif price is None:
        budget.release(ceiling, held=ceiling)
    else:
        budget.release(ceiling, *price(inner.result()))


async def _attempt(
    send: Send, budget: RunBudget | None, ceiling: float, retry: Retry, price: Price | None
) -> BetaMessage:
    if budget is None:
        return await send()
    await budget.reserve(ceiling)
    inner = asyncio.ensure_future(send())
    try:
        return await asyncio.shield(inner)
    except asyncio.CancelledError:
        await _settle_late(inner, budget, ceiling, retry, price)
        raise
    except BaseException as error:
        budget.release(ceiling, held=_held(error, ceiling))
        raise


async def reserved_call(
    send: Send,
    budget: RunBudget | None,
    ceiling: float,
    key: str,
    retry: Retry = Retry(),
    price: Price | None = None,
) -> BetaMessage:
    tried = 0
    while True:
        try:
            return await _attempt(send, budget, ceiling, retry, price)
        except anthropic.APIError as error:
            tried += 1
            if tried >= retry.attempts or not retryable(error):
                raise AgentFailedError(f"{key} failed: {type(error).__name__}") from error
            delay = retry_delay(error, retry, tried)
        await asyncio.sleep(delay)
