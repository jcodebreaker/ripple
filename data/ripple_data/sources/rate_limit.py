import asyncio

from ripple_contracts.errors import ValidationFailed
from ripple_data.sources.clock import Clock


class TokenBucket:
    def __init__(self, rate_per_second: float, clock: Clock, capacity: float = 1.0) -> None:
        if rate_per_second <= 0 or capacity < 1:
            raise ValidationFailed("rate must be positive and capacity at least one token")
        self._rate = rate_per_second
        self._capacity = capacity
        self._clock = clock
        self._tokens = capacity
        self._stamp = clock.monotonic()
        self._paused_until = self._stamp
        self._lock = asyncio.Lock()

    def pause(self, seconds: float) -> None:
        self._paused_until = max(self._paused_until, self._clock.monotonic() + seconds)

    async def acquire(self) -> None:
        async with self._lock:
            while (wait := self._paused_until - self._clock.monotonic()) > 0:
                await self._clock.sleep(wait)
            self._refill()
            while self._tokens < 1.0:
                await self._clock.sleep((1.0 - self._tokens) / self._rate)
                self._refill()
            self._tokens -= 1.0

    def _refill(self) -> None:
        now = self._clock.monotonic()
        self._tokens = min(self._capacity, self._tokens + (now - self._stamp) * self._rate)
        self._stamp = now
