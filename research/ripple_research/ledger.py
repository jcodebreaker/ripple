from ripple_contracts.models import PIPELINE_VERSION, LedgerEntry, LedgerNode, Snapshot
from ripple_research.context import RunContext
from ripple_research.roles import model_cutoffs, model_ids

LEDGER_SESSIONS = (1, 5, 21)


def session_index(snapshot: Snapshot, sessions: int) -> int | None:
    matches = [i for i, g in enumerate(snapshot.grid) if g.us_sessions == sessions]
    return matches[-1] if matches else None


def ledger_nodes(snapshot: Snapshot) -> list[LedgerNode]:
    nodes: list[LedgerNode] = []
    for sessions in LEDGER_SESSIONS:
        index = session_index(snapshot, sessions)
        if index is None:
            continue
        nodes.extend(
            LedgerNode(
                entity_id=n.entity_id,
                us_sessions=sessions,
                total_p05=n.total.p05[index],
                total_p10=n.total.p10[index],
                total_p50=n.total.p50[index],
                total_p90=n.total.p90[index],
                total_p95=n.total.p95[index],
                effect_p50=n.effect.p50[index],
            )
            for n in snapshot.nodes
        )
    return nodes


def ledger_entry(context: RunContext, snapshot: Snapshot) -> LedgerEntry:
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=context.clock.now(),
        run_id=context.run_id,
        snapshot_id=snapshot.snapshot_id,
        question=context.request.question,
        pipeline_version=PIPELINE_VERSION,
        engine_version=context.engine.version,
        model_ids=model_ids(),
        model_cutoffs=model_cutoffs(),
        research_mode=context.mode,
        spec_hash=snapshot.spec_hash,
        seed=snapshot.seed,
        nodes=ledger_nodes(snapshot),
        branch_probs={s.scenario_id: s.probability for s in snapshot.scenarios},
        resolution_rule=f"hub_move_day:{snapshot.hub_id}:3sigma",
        prev_hash="",
        entry_hash="",
    )
