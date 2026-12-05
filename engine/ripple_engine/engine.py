from ripple_contracts.enums import Stage
from ripple_contracts.models import (
    DiffItem,
    ScenarioSpec,
    Shock,
    Slot,
    Snapshot,
    ValueProvenance,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_engine import coverage, diffing, provenance, spec_builder
from ripple_engine.errors import InvalidSpecError
from ripple_engine.model import compile_model
from ripple_engine.snapshot import build_snapshot, run_simulation
from ripple_engine.spec_builder import verify_hash

ENGINE_VERSION = "0.1.0"


class MonteCarloEngine:
    version: str = ENGINE_VERSION

    def build_spec(self, shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec:
        return spec_builder.build_spec(shock, kb, run_id)

    def coverage(self, spec: ScenarioSpec) -> list[Slot]:
        return coverage.coverage(verify_hash(spec))

    def simulate(
        self,
        spec: ScenarioSpec,
        stage: Stage,
        version: int,
        n_runs: int,
        previous: Snapshot | None = None,
    ) -> Snapshot:
        if n_runs < 1:
            raise InvalidSpecError("a simulation needs at least one run")
        result = run_simulation(compile_model(verify_hash(spec)), stage, n_runs)
        return build_snapshot(result, stage, version, previous, self.version)

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]:
        return diffing.diff(previous_spec, previous, current_spec, current)

    def provenance(
        self, spec: ScenarioSpec, snapshot: Snapshot, value_id: str, kb: KnowledgeBase
    ) -> ValueProvenance:
        return provenance.provenance(spec, snapshot, value_id, kb)


def create_engine() -> MonteCarloEngine:
    return MonteCarloEngine()
