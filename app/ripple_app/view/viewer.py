from ripple_app.view.diff import diff
from ripple_app.view.labels import label_spec
from ripple_app.view.snapshot import compose
from ripple_contracts.models import DiffItem, ScenarioSpec, Snapshot
from ripple_contracts.results import SimResult
from ripple_engine import SHIPPED_REGISTRY, Registry


class SnapshotViewer:
    def __init__(self, registry: Registry = SHIPPED_REGISTRY) -> None:
        self._registry = registry

    def label(self, spec: ScenarioSpec) -> ScenarioSpec:
        return label_spec(spec, self._registry.words())

    def snapshot(
        self,
        spec: ScenarioSpec,
        result: SimResult,
        version: int,
        previous: Snapshot | None,
    ) -> Snapshot:
        return compose(spec, result, version, previous)

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]:
        return diff(previous_spec, previous, current_spec, current)
