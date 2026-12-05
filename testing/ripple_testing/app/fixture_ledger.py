from datetime import datetime

from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import LedgerEntry, LedgerNode, NodeSeries, Snapshot

LEDGER_SESSIONS = (1, 5, 21)
FIXTURE_MODELS = {
    "structurer": "offline-rules",
    "planner": "app-fixture",
    "link_researcher": "app-fixture",
    "analogue_researcher": "app-fixture",
    "player_profiler": "app-fixture",
    "extractor": "app-fixture",
}


def _index_for(snapshot: Snapshot, sessions: int) -> int:
    points = [g for g in snapshot.grid if g.us_sessions == sessions]
    return max(points, key=lambda g: g.t_hours).i


def _ledger_node(node: NodeSeries, sessions: int, index: int) -> LedgerNode:
    total = node.total
    return LedgerNode(
        entity_id=node.entity_id,
        us_sessions=sessions,
        total_p05=total.p05[index],
        total_p10=total.p10[index],
        total_p50=total.p50[index],
        total_p90=total.p90[index],
        total_p95=total.p95[index],
        effect_p50=node.effect.p50[index],
    )


def ledger_entry(
    snapshot: Snapshot, question: str, mode: ResearchMode, created_at: datetime
) -> LedgerEntry:
    nodes = [
        _ledger_node(node, sessions, _index_for(snapshot, sessions))
        for node in snapshot.nodes
        for sessions in LEDGER_SESSIONS
    ]
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=created_at,
        run_id=snapshot.run_id,
        snapshot_id=snapshot.snapshot_id,
        question=question,
        pipeline_version=snapshot.pipeline_version,
        engine_version=snapshot.engine_version,
        model_ids=dict(FIXTURE_MODELS),
        model_cutoffs={},
        research_mode=mode,
        spec_hash=snapshot.spec_hash,
        seed=snapshot.seed,
        nodes=nodes,
        branch_probs={s.scenario_id: s.probability for s in snapshot.scenarios},
        resolution_rule=f"hub_move_day:{snapshot.hub_id}:3sigma",
        prev_hash="",
        entry_hash="",
    )
