from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec, Shock, Slot
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.results import SimResult
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.registry import LEGACY, Registry
from ripple_engine.plan.model import compile_model
from ripple_engine.sensitivity import coverage
from ripple_engine.simulate.result import build_result, run_simulation
from ripple_engine.spec import build
from ripple_engine.spec.build import verify_hash


class MonteCarloEngine:
    def __init__(self, registry: Registry = LEGACY) -> None:
        self.registry = registry

    def build_spec(self, shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec:
        return build.build_spec(shock, kb, run_id, self.registry)

    def coverage(self, spec: ScenarioSpec) -> list[Slot]:
        return coverage.coverage(verify_hash(spec), self.registry)

    def simulate(self, spec: ScenarioSpec, stage: Stage, n_runs: int) -> SimResult:
        if n_runs < 1:
            raise InvalidSpecError("a simulation needs at least one run")
        model = compile_model(verify_hash(spec), self.registry)
        simulation = run_simulation(model, stage, n_runs)
        return build_result(simulation, stage)


def create_engine(registry: Registry = LEGACY) -> MonteCarloEngine:
    return MonteCarloEngine(registry)
