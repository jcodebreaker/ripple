from typing import Protocol

from ripple_contracts.models import DiffItem, ScenarioSpec, Snapshot
from ripple_contracts.results import SimResult


class Viewer(Protocol):
    def label(self, spec: ScenarioSpec) -> ScenarioSpec: ...

    def snapshot(
        self,
        spec: ScenarioSpec,
        result: SimResult,
        version: int,
        previous: Snapshot | None,
    ) -> Snapshot: ...

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]: ...
