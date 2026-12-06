from dataclasses import dataclass, replace

import numpy as np

from ripple_contracts.models import ScenarioSpec
from ripple_engine.arrays import FloatArray
from ripple_engine.params.draws import Streams
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import draw, mean_draws
from ripple_engine.sensitivity.coverage import shock_fixed
from ripple_engine.simulate.drivers import node_terms
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.run import Outcome, run
from ripple_testing.goldens.core import Json


@dataclass(frozen=True)
class Simulated:
    model: Model
    outcome: Outcome
    final: FloatArray


def simulate_raw(spec: ScenarioSpec, n_runs: int, seed: int) -> Simulated:
    model = compile_model(spec)
    outcome = run(model, draw(model, Streams(seed), n_runs))
    return Simulated(model=model, outcome=outcome, final=final_effect(model, outcome))


def edge_component(
    spec: ScenarioSpec, edge_id: str, entity_id: str, n_runs: int, seed: int
) -> FloatArray:
    model = compile_model(spec)
    draws = shock_fixed(model, draw(model, Streams(seed), n_runs))
    column = [e.edge_id for e in model.layout.edges].index(edge_id)
    exists = draws.exists.copy()
    exists[:, column] = 0.0
    node = model.layout.index(entity_id)
    full = final_effect(model, run(model, draws))[:, node]
    without = final_effect(model, run(model, replace(draws, exists=exists)))[:, node]
    return np.asarray(full - without, dtype=np.float64)


def array(values: FloatArray) -> Json:
    found: Json = values.tolist()
    return found


def mean_mode(spec: ScenarioSpec) -> Json:
    model = compile_model(spec)
    outcome = run(model, mean_draws(model))
    shock = outcome.primary
    primary = {"r1": shock.r1, "drift": shock.drift, "f1": shock.f1, "fd": shock.fd}
    primary |= {"g": shock.g, "gd": shock.gd, "demand": shock.demand}
    return {
        "primary": {k: array(v) for k, v in primary.items()},
        "secondary": array(outcome.sec),
        "action_weights": array(outcome.weights),
        "action": outcome.action.tolist(),
        "tau": array(outcome.tau),
        "shape": array(outcome.shape),
        "final_effect": array(final_effect(model, outcome)),
        "driver_terms": [[t.value for t in terms] for terms in node_terms(model)],
    }


def relative_spread(values: FloatArray) -> float | None:
    size = float(np.mean(np.abs(values)))
    if size <= 1e-12:
        return None
    return float(np.sqrt(np.mean(np.square(values)))) / size
