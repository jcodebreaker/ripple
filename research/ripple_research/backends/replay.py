from pydantic import BaseModel, ValidationError

from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.fixtures import FixtureCall, Manifest, Recording
from ripple_research.clock import Clock
from ripple_research.errors import FixtureInvalidError, FixtureKeyMissingError

MS_PER_S = 1000.0
HAND_AUTHORED = "hand-authored"


class ReplayBackend:
    def __init__(self, manifest: Manifest | Recording, speed: float, clock: Clock) -> None:
        self._calls = {c.key: c for c in manifest.calls}
        self._speed = max(0.0, speed)
        self._clock = clock
        self._hand_authored = manifest.recorded_with.startswith(HAND_AUTHORED)

    def provenance(self, call: FixtureCall) -> str:
        return HAND_AUTHORED if self._hand_authored else f"replay:{call.model}"

    def fixture(self, key: str) -> FixtureCall:
        found = self._calls.get(key)
        if found is None:
            raise FixtureKeyMissingError(f"the fixture has no recorded call {key}")
        return found

    async def _wait(self, delay_ms: float) -> None:
        await self._clock.sleep(max(0.0, delay_ms) * self._speed / MS_PER_S)

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        recorded = self.fixture(request.key)
        elapsed = 0
        for step in recorded.steps:
            await self._wait(step.delay_ms)
            elapsed += step.delay_ms
            await progress(step.state, step.detail)
        await self._wait(recorded.delay_ms - elapsed)
        try:
            output = request.output_type.model_validate(recorded.output)
        except ValidationError as error:
            raise FixtureInvalidError(
                f"recorded call {request.key} has an invalid output"
            ) from error
        return CallResult(
            output=output, model=self.provenance(recorded), served_model=recorded.model
        )

    async def aclose(self) -> None:
        return None
