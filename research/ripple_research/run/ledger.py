from ripple_contracts.models import PIPELINE_VERSION, LedgerEntry, LedgerNode, ScenarioSpec
from ripple_contracts.results import SimResult
from ripple_research.roles import model_cutoffs, model_ids
from ripple_research.run.judging import is_judged
from ripple_research.run.simulate import Simulated
from ripple_research.state.context import RunContext

LEDGER_SESSIONS = (1, 5, 21)


def session_index(spec: ScenarioSpec, sessions: int) -> int | None:
    matches = [i for i, g in enumerate(spec.grid) if g.us_sessions == sessions]
    return matches[-1] if matches else None


def ledger_nodes(spec: ScenarioSpec, result: SimResult, order: list[str]) -> list[LedgerNode]:
    by_id = {n.entity_id: n for n in result.nodes}
    nodes: list[LedgerNode] = []
    for sessions in LEDGER_SESSIONS:
        index = session_index(spec, sessions)
        if index is None:
            continue
        nodes.extend(
            LedgerNode(
                entity_id=k,
                us_sessions=sessions,
                total_p05=by_id[k].total.p05[index],
                total_p10=by_id[k].total.p10[index],
                total_p50=by_id[k].total.p50[index],
                total_p90=by_id[k].total.p90[index],
                total_p95=by_id[k].total.p95[index],
                effect_p50=by_id[k].effect.p50[index],
            )
            for k in order
        )
    return nodes


def branch_probs(result: SimResult) -> dict[str, float]:
    if result.player is None:
        return {}
    return {g.action_id: g.probability for g in result.player.groups}


def ledger_entry(context: RunContext, final: Simulated) -> LedgerEntry:
    spec, result = final.spec, final.result
    order = [n.entity.entity_id for n in spec.nodes]
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=context.clock.now(),
        run_id=context.run_id,
        snapshot_id=final.snapshot.snapshot_id,
        question=context.request.question,
        pipeline_version=PIPELINE_VERSION,
        engine_version=result.engine_version,
        model_ids=model_ids(is_judged(spec)),
        model_cutoffs=model_cutoffs(),
        research_mode=context.mode,
        spec_hash=result.spec_hash,
        seed=result.seed,
        nodes=ledger_nodes(spec, result, order),
        branch_probs=branch_probs(result),
        resolution_rule=f"hub_move_day:{spec.shock.target_id}:3sigma",
        prev_hash="",
        entry_hash="",
    )
