from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import numpy as np

from ripple_contracts.dists import Point
from ripple_contracts.enums import SlotStatus
from ripple_contracts.models import ScenarioSpec, Slot
from ripple_contracts.refs import MAGNITUDE, PRICED_IN, ShockSlot
from ripple_engine.arrays import FloatArray, IntArray
from ripple_engine.params.draws import Draws, Streams
from ripple_engine.plan.model import Model, compile_model
from ripple_engine.plan.sampling import draw, fix_slot, simulation_seed
from ripple_engine.simulate.paths import WORKERS, final_effect
from ripple_engine.simulate.quantiles import round_one
from ripple_engine.simulate.run import run

COVERAGE_RUNS = 500
OPEN_VOI = 0.02
UNSETTLED = frozenset({SlotStatus.KB, SlotStatus.OPEN})
OPEN_CONFIDENCE = 0.8
TOP_NODES = 10


@dataclass(frozen=True)
class Passes:
    draws: Draws
    reference: Draws
    top: IntArray
    exposed: IntArray
    spread: float
    exposed_spread: FloatArray


def coverage_seed(spec: ScenarioSpec) -> int:
    return simulation_seed(spec, "coverage", COVERAGE_RUNS)


def largest(model: Model, final: FloatArray, with_hub: bool) -> IntArray:
    medians = np.median(final, axis=0)
    ids = model.layout.node_ids
    pool = [i for i in range(len(ids)) if with_hub or i != model.layout.hub]
    order = sorted(pool, key=lambda i: (-abs(float(medians[i])), ids[i]))
    return np.array(order[:TOP_NODES], dtype=np.int64)


def finals(model: Model, draws: Draws) -> FloatArray:
    return final_effect(model, run(model, draws))


def shock_fixed(model: Model, draws: Draws) -> Draws:
    fixed = fix_slot(fix_slot(draws, model, PRICED_IN), model, MAGNITUDE)
    z = {
        k: np.full(draws.n, -t.scale if t.fallback else t.mu)
        for k, t in model.reaction.windows.items()
    }
    return replace(fixed, z=z)


def passes(model: Model, n_runs: int) -> Passes:
    draws = draw(model, Streams(coverage_seed(model.spec)), n_runs)
    final = finals(model, draws)
    top = largest(model, final, with_hub=True)
    exposed = largest(model, final, with_hub=False)
    reference = shock_fixed(model, draws)
    return Passes(
        draws=draws,
        reference=reference,
        top=top,
        exposed=exposed,
        spread=float(np.var(final[:, top].sum(axis=1))),
        exposed_spread=np.var(finals(model, reference)[:, exposed], axis=0),
    )


def shock_voi(model: Model, found: Passes, fixed: Draws) -> float:
    if found.spread <= 0.0:
        return 0.0
    ratio = float(np.var(finals(model, fixed)[:, found.top].sum(axis=1))) / found.spread
    return 1.0 - ratio


def exposure_voi(model: Model, found: Passes, fixed: Draws) -> float:
    after = np.var(finals(model, fixed)[:, found.exposed], axis=0)
    live = found.exposed_spread > 0.0
    if not np.any(live):
        return 0.0
    return float(np.max(1.0 - after[live] / found.exposed_spread[live]))


def voi(model: Model, found: Passes, slot: Slot) -> float:
    if isinstance(slot.dist, Point):
        return 0.0
    ref = model.refs[slot.slot_id]
    shock = isinstance(ref, ShockSlot)
    base = found.draws if shock else found.reference
    fixed = fix_slot(base, model, ref)
    if fixed is base:
        return 0.0
    value = shock_voi(model, found, fixed) if shock else exposure_voi(model, found, fixed)
    return round_one(min(1.0, max(0.0, value)))


def slot_voi(model: Model, n_runs: int = COVERAGE_RUNS) -> dict[str, float]:
    found = passes(model, n_runs)
    slots = model.spec.slots
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        values = list(pool.map(lambda s: voi(model, found, s), slots))
    return {s.slot_id: v for s, v in zip(slots, values, strict=True)}


def with_voi(slot: Slot, value: float) -> Slot:
    if slot.status not in UNSETTLED:
        return slot.model_copy(update={"voi": value})
    opened = value >= OPEN_VOI and slot.confidence < OPEN_CONFIDENCE
    status = SlotStatus.OPEN if opened else SlotStatus.KB
    return slot.model_copy(update={"voi": value, "status": status})


def coverage(spec: ScenarioSpec) -> list[Slot]:
    values = slot_voi(compile_model(spec))
    return [with_voi(s, values[s.slot_id]) for s in spec.slots]
