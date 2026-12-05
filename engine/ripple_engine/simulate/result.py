from dataclasses import dataclass

from ripple_contracts.enums import Stage
from ripple_contracts.results import Contribution, NodeResult, SimResult
from ripple_engine.kernels.timing import FIRST_CLOSE_HOURS, grid_index, half_width_80
from ripple_engine.params import dists
from ripple_engine.params.draws import Streams
from ripple_engine.plan.model import Model
from ripple_engine.plan.sampling import draw, simulation_seed
from ripple_engine.simulate.drivers import node_terms
from ripple_engine.simulate.outcomes import player_outcome
from ripple_engine.simulate.paths import PathSummary, summarise
from ripple_engine.simulate.quantiles import (
    MEDIAN,
    band,
    prob_down,
    quantile_series,
    rounded,
    sigma_units,
)
from ripple_engine.simulate.run import Outcome, run
from ripple_engine.version import ENGINE_VERSION

PRICED_IN_LIMIT = 0.5
CONFLICT_RATIO = 2.0


@dataclass(frozen=True)
class Simulation:
    model: Model
    outcome: Outcome
    summary: PathSummary
    seed: int


def run_simulation(model: Model, stage: Stage, n_runs: int) -> Simulation:
    seed = simulation_seed(model.spec, stage, n_runs)
    streams = Streams(seed)
    draws = draw(model, streams, n_runs)
    outcome = run(model, draws)
    summary = summarise(model, outcome, streams, draws.params.recalibration)
    return Simulation(model=model, outcome=outcome, summary=summary, seed=seed)


def usual_range(model: Model, index: int) -> list[float]:
    vol = model.spec.nodes[index].state.implied_vol_annual
    return rounded(half_width_80(vol, model.layout.sessions))


def priced_in_conflict(simulation: Simulation, index: int, width: list[float]) -> bool:
    model = simulation.model
    if index != model.layout.hub:
        return False
    first_close = grid_index(model.spec, FIRST_CLOSE_HOURS)
    move = abs(float(simulation.summary.effect[MEDIAN, index, first_close]))
    priced = dists.mean(model.priced_in)
    return priced > PRICED_IN_LIMIT and move > CONFLICT_RATIO * width[first_close]


def node_result(simulation: Simulation, index: int, terms: list[Contribution]) -> NodeResult:
    model, summary = simulation.model, simulation.summary
    state = model.spec.nodes[index].state
    width = usual_range(model, index)
    median = float(summary.effect[MEDIAN, index, -1])
    return NodeResult(
        entity_id=model.layout.node_ids[index],
        effect=quantile_series(summary.effect[:, index, :]),
        total=band(summary.total[:, index, :]),
        usual_range_80=width,
        sigma_units_final=sigma_units(median, state.implied_vol_annual),
        prob_down=prob_down(summary.final[:, index]),
        priced_in_conflict=priced_in_conflict(simulation, index, width),
        contributions=terms,
    )


def build_result(simulation: Simulation, stage: Stage) -> SimResult:
    model = simulation.model
    terms = node_terms(model)
    config = model.player
    return SimResult(
        spec_hash=model.spec.input_hash,
        engine_version=ENGINE_VERSION,
        stage=stage,
        n_runs=int(simulation.outcome.action.size),
        seed=simulation.seed,
        few_analogues=model.reaction.few,
        nodes=[node_result(simulation, i, terms[i]) for i in range(model.layout.n_nodes)],
        player=None
        if config is None
        else player_outcome(
            config.player,
            simulation.outcome.action,
            simulation.summary.final,
            model.layout.node_ids,
        ),
    )
