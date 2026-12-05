from ripple_app.view.diff import diff
from ripple_app.view.snapshot import compose
from ripple_contracts.models import DiffItem, ScenarioSpec, Snapshot
from ripple_contracts.results import SimResult


class SnapshotViewer:
    def snapshot(
        self,
        spec: ScenarioSpec,
        result: SimResult,
        version: int,
        previous: Snapshot | None,
        engine_version: str,
    ) -> Snapshot:
        return compose(spec, result, version, previous, engine_version)

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]:
        return diff(previous_spec, previous, current_spec, current)
