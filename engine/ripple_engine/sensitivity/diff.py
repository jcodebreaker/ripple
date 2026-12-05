import numpy as np

from ripple_contracts.models import ScenarioSpec, Slot
from ripple_contracts.results import Attribution, FinalQuantiles
from ripple_engine.params.draws import Draws, Streams
from ripple_engine.params.registry import LEGACY, Registry
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import draw, redraw
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.quantiles import rounded
from ripple_engine.simulate.run import run

CAUSE_RUNS = 500


def summary(model: Model, draws: Draws) -> FinalQuantiles:
    final = final_effect(model, run(model, draws))
    low, mid, high = (rounded(v) for v in np.quantile(final, [0.10, 0.50, 0.90], axis=0))
    ids = model.layout.node_ids
    return FinalQuantiles(
        p10=dict(zip(ids, low, strict=True)),
        p50=dict(zip(ids, mid, strict=True)),
        p90=dict(zip(ids, high, strict=True)),
    )


def replay(
    spec: ScenarioSpec, seed: int, n_runs: int, registry: Registry = LEGACY
) -> FinalQuantiles:
    model = compile_model(spec, registry)
    return summary(model, draw(model, Streams(seed), n_runs))


def reverted(spec: ScenarioSpec, slot: Slot) -> ScenarioSpec:
    slots = [slot if s.slot_id == slot.slot_id else s for s in spec.slots]
    return spec.model_copy(update={"slots": slots})


def attribute(
    previous_spec: ScenarioSpec,
    current_spec: ScenarioSpec,
    seed: int,
    slot_ids: list[str],
    registry: Registry = LEGACY,
) -> Attribution:
    old = {s.slot_id: s for s in previous_spec.slots}
    streams = Streams(seed)
    model = compile_model(current_spec, registry)
    draws = draw(model, streams, CAUSE_RUNS)
    base = summary(model, draws)
    whole = replay(previous_spec, seed, CAUSE_RUNS, registry)
    passes = {}
    for slot_id in slot_ids:
        other = compile_model(reverted(current_spec, old[slot_id]), registry)
        changed = redraw(draws, other, streams, other.refs[slot_id])
        passes[slot_id] = summary(other, changed)
    return Attribution(base=base, whole=whole, passes=passes)
