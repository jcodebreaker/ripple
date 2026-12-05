import hashlib

from ripple_contracts.enums import DistKind, SlotStatus, Stage
from ripple_contracts.models import (
    CONTRACT_VERSION,
    DiffItem,
    NodeSeries,
    ScenarioSpec,
    Shock,
    Slot,
    Snapshot,
    ValueProvenance,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.testing.fake_diff import diff_snapshots
from ripple_contracts.testing.fake_numbers import NodeFinal, node_finals
from ripple_contracts.testing.fake_provenance import resolve_value
from ripple_contracts.testing.fake_series import node_series, ranks
from ripple_contracts.testing.fake_spec import build_fake_spec
from ripple_contracts.testing.fake_story import chapters, meta, players_and_scenarios, timeline

OPEN_VOI = 0.02
OPEN_CONFIDENCE = 0.8


def simulation_seed(spec: ScenarioSpec, stage: Stage, n_runs: int) -> int:
    digest = hashlib.sha256(f"{spec.input_hash}:{stage}:{n_runs}".encode()).hexdigest()
    return int(digest[:15], 16)


def _with_voi(slot: Slot) -> Slot:
    voi = (
        0.0
        if slot.dist is not None and slot.dist.kind == DistKind.POINT
        else 0.5 * (1.0 - slot.confidence)
    )
    status = slot.status
    if voi >= OPEN_VOI and slot.confidence < OPEN_CONFIDENCE:
        status = SlotStatus.OPEN
    return slot.model_copy(update={"voi": round(voi, 6), "status": status})


def _ranked_series(
    spec: ScenarioSpec, finals: list[NodeFinal], previous: Snapshot | None
) -> list[NodeSeries]:
    order = ranks(finals)
    before = {} if previous is None else {n.entity_id: n.rank for n in previous.nodes}
    nodes = [
        node_series(spec, f, order[f.node.entity.entity_id], before.get(f.node.entity.entity_id))
        for f in finals
    ]
    return sorted(nodes, key=lambda n: n.rank)


class FakeEngine:
    version: str = "0.0.0-fake"

    def build_spec(self, shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec:
        return build_fake_spec(shock, kb, run_id)

    def coverage(self, spec: ScenarioSpec) -> list[Slot]:
        return [_with_voi(s) for s in spec.slots]

    def simulate(
        self,
        spec: ScenarioSpec,
        stage: Stage,
        version: int,
        n_runs: int,
        previous: Snapshot | None = None,
    ) -> Snapshot:
        finals = node_finals(spec)
        nodes = _ranked_series(spec, finals, previous)
        players, scenarios = players_and_scenarios(spec, finals)
        return Snapshot(
            snapshot_id=f"{spec.run_id}:v{version}",
            run_id=spec.run_id,
            version=version,
            stage=stage,
            preliminary=stage != Stage.FINAL,
            created_at=spec.created_at,
            n_runs=n_runs,
            seed=simulation_seed(spec, stage, n_runs),
            spec_id=spec.spec_id,
            spec_hash=spec.input_hash,
            pipeline_version=spec.pipeline_version,
            engine_version=self.version,
            contract_version=CONTRACT_VERSION,
            hub_id=spec.shock.target_id,
            meta=meta(spec),
            grid=list(spec.grid),
            nodes=nodes,
            players=players,
            scenarios=scenarios,
            timeline=timeline(spec),
            chapters=chapters(spec),
        )

    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]:
        return diff_snapshots(previous_spec, previous, current_spec, current)

    def provenance(
        self, spec: ScenarioSpec, snapshot: Snapshot, value_id: str, kb: KnowledgeBase
    ) -> ValueProvenance:
        return resolve_value(spec, snapshot, value_id, kb)
