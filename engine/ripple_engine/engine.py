from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec, Shock, Slot
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.results import SimResult
from ripple_engine import coverage, spec_builder
from ripple_engine.errors import InvalidSpecError
from ripple_engine.model import compile_model
from ripple_engine.result import build_result, run_simulation
from ripple_engine.spec_builder import verify_hash

ENGINE_VERSION = "0.1.0"


class MonteCarloEngine:
    version: str = ENGINE_VERSION

    def build_spec(self, shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec:
        return spec_builder.build_spec(shock, kb, run_id)

    def coverage(self, spec: ScenarioSpec) -> list[Slot]:
        return coverage.coverage(verify_hash(spec))

    def simulate(self, spec: ScenarioSpec, stage: Stage, n_runs: int) -> SimResult:
        if n_runs < 1:
            raise InvalidSpecError("a simulation needs at least one run")
        simulation = run_simulation(compile_model(verify_hash(spec)), stage, n_runs)
        return build_result(simulation, stage)


def create_engine() -> MonteCarloEngine:
    return MonteCarloEngine()
