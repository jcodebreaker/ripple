from itertools import zip_longest

from ripple_app.view.provenance import provenance as resolve
from ripple_app.view.snapshot import compose
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_contracts.refs import MAGNITUDE, PRICED_IN
from ripple_engine import create_engine
from ripple_engine.arrays import FloatArray
from ripple_engine.params.registry import LEGACY
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.drivers import node_terms
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.run import run
from ripple_testing import InMemoryKB
from ripple_testing.engine import few_events, point, set_slot
from ripple_testing.goldens.core import Json, dump

RUN_COUNTS = (2000, 10000)
STAGE_RUNS = tuple(
    (stage, runs) for stage in (Stage.V0, Stage.V1, Stage.FINAL) for runs in RUN_COUNTS
)
VARIANT_RUNS = 2000
FALLBACK_ANALOGUES = 2
BOUNDARY_ANALOGUES = 3
CAPPED_CUT = 0.7
FLOORED_CUT = 0.04
FORK_RUNS = 2000
FORK_PRICED_IN = 0.5
PROVENANCE_IDS = 20
SLOT_KINDS = (":exposure", ":exists", ":sign")


def array(values: FloatArray) -> Json:
    found: Json = values.tolist()
    return found


def composed(
    spec: ScenarioSpec, stage: Stage, version: int, n_runs: int, previous: Snapshot | None = None
) -> Snapshot:
    engine = create_engine()
    return compose(spec, engine.simulate(spec, stage, n_runs), version, previous)


def snapshots(spec: ScenarioSpec) -> dict[str, Snapshot]:
    return {f"{s}@{n}": composed(spec, s, 1, n) for s, n in STAGE_RUNS}


def mean_mode(spec: ScenarioSpec) -> Json:
    model = compile_model(spec, LEGACY)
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


def fork(spec: ScenarioSpec) -> Json:
    forked = set_slot(spec, PRICED_IN, point(FORK_PRICED_IN))
    before = composed(spec, Stage.V0, 0, FORK_RUNS)
    after = composed(forked, Stage.V1, 1, FORK_RUNS, before)
    items = SnapshotViewer().diff(spec, before, forked, after)
    return {"input_hash": forked.input_hash, "diff": [dump(item) for item in items]}


def node_value_ids(snapshot: Snapshot) -> list[str]:
    found = []
    for position, node in enumerate(snapshot.nodes):
        kinds = ["e:p50:final", "e:p05:7", "t:p95:12", "b:final", "d:0", "mcap"]
        kinds = [k for k in kinds if k != "mcap" or node.mcap_usd is not None]
        kinds = [k for k in kinds if k != "d:0" or node.drivers]
        found.append(f"n:{node.entity_id}:{kinds[position % len(kinds)]}")
    return found


def slot_value_ids(spec: ScenarioSpec, wanted: int) -> list[str]:
    with_number = [s.slot_id for s in spec.slots if s.dist is not None]
    by_kind = [[s for s in with_number if s.endswith(kind)] for kind in SLOT_KINDS]
    mixed = [s for group in zip_longest(*by_kind) for s in group if s is not None]
    return [f"s:{s}" for s in mixed[: max(0, wanted)]]


def value_ids(spec: ScenarioSpec, snapshot: Snapshot) -> list[str]:
    shares = [
        f"p:{p.player.player_id}:{a.action_id}" for p in snapshot.players for a in p.histogram
    ]
    groups = [f"sc:{s.scenario_id}:{f}" for s in snapshot.scenarios for f in ("p", "hub")]
    fixed = node_value_ids(snapshot) + shares[:2] + groups[:2]
    found = fixed + slot_value_ids(spec, PROVENANCE_IDS - len(fixed))
    return found[:PROVENANCE_IDS]


def provenance(spec: ScenarioSpec, final: Snapshot) -> Json:
    kb = InMemoryKB()
    return {
        value_id: dump(resolve(spec, final, value_id, kb)) for value_id in value_ids(spec, final)
    }


def engine_golden(spec: ScenarioSpec) -> Json:
    engine = create_engine()
    found = snapshots(spec)
    final = found[f"{Stage.FINAL}@{STAGE_RUNS[-1][1]}"]
    return {
        "input_hash": spec.input_hash,
        "node_ids": [node.entity_id for node in final.nodes],
        "snapshots": {k: dump(v) for k, v in found.items()},
        "mean_mode": mean_mode(spec),
        "coverage": {s.slot_id: dump(s) for s in engine.coverage(spec)},
        "fork": fork(spec),
        "provenance": provenance(spec, final),
    }


def variants(key: ScenarioSpec, cut: ScenarioSpec) -> dict[str, ScenarioSpec]:
    return {
        "key_person_two_analogues": few_events(key, FALLBACK_ANALOGUES),
        "key_person_three_analogues": few_events(key, BOUNDARY_ANALOGUES),
        "spend_cut_two_analogues": few_events(cut, FALLBACK_ANALOGUES),
        "spend_cut_of_70_percent": set_slot(cut, MAGNITUDE, point(CAPPED_CUT)),
        "spend_cut_of_4_percent": set_slot(cut, MAGNITUDE, point(FLOORED_CUT)),
    }


def variant_golden(spec: ScenarioSpec) -> Json:
    found = composed(spec, Stage.FINAL, 1, VARIANT_RUNS)
    return {"input_hash": spec.input_hash, "snapshot": dump(found), "mean_mode": mean_mode(spec)}
