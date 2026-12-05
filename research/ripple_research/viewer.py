from typing import Protocol

from ripple_contracts.models import DiffItem, ScenarioSpec, Snapshot
from ripple_contracts.results import SimResult


class Viewer(Protocol):
    def snapshot(
        self,
        spec: ScenarioSpec,
        result: SimResult,
        version: int,
        previous: Snapshot | None,
        engine_version: str,
    ) -> Snapshot: ...

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]: ...
