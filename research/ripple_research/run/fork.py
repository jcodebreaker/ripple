from ripple_contracts.dists import Point, PointParams
from ripple_contracts.enums import DistKind, SlotKind, Stage
from ripple_contracts.errors import NotFoundError
from ripple_contracts.hashing import shock_content_id
from ripple_contracts.models import RunDone, ScenarioSpec, ShockParsed, Slot
from ripple_research.question.shock import apply_overrides
from ripple_research.run.judging import is_judged
from ripple_research.run.ledger import ledger_entry
from ripple_research.run.simulate import Shown, emit_diff, simulate
from ripple_research.run.specs import next_version
from ripple_research.state.context import RunContext


def _magnitude_slot(slot: Slot, magnitude: float | None) -> Slot:
    if slot.kind != SlotKind.SHOCK_MAGNITUDE or magnitude is None:
        return slot
    return slot.model_copy(
        update={"dist": Point(kind=DistKind.POINT, params=PointParams(value=magnitude))}
    )


def _spec_for(
    context: RunContext, run_id: str, latest: ScenarioSpec, spec_hash: str
) -> ScenarioSpec | None:
    if latest.input_hash == spec_hash:
        return latest
    for version in range(latest.spec_version - 1, -1, -1):
        try:
            spec = context.kb.load_spec(run_id, version)
        except NotFoundError:
            continue
        if spec.input_hash == spec_hash:
            return spec
    return None


def parent_result(context: RunContext, run_id: str, latest: ScenarioSpec) -> Shown | None:
    try:
        snapshot = context.kb.load_snapshot(run_id)
    except NotFoundError:
        return None
    spec = _spec_for(context, run_id, latest, snapshot.spec_hash)
    return Shown(spec, snapshot) if spec is not None else None


def unjudged(context: RunContext, run_id: str, latest: ScenarioSpec) -> ScenarioSpec:
    for version in range(latest.spec_version, -1, -1):
        try:
            spec = (
                latest if version == latest.spec_version else context.kb.load_spec(run_id, version)
            )
        except NotFoundError:
            continue
        if not is_judged(spec):
            return spec
    return latest


def fork_spec(context: RunContext, parent_run_id: str) -> ScenarioSpec:
    latest = context.kb.load_spec(parent_run_id)
    parent = unjudged(context, parent_run_id, latest)
    target = context.entity(parent.shock.target_id)
    overrides = context.request.assumption_overrides
    staged_shock = apply_overrides(parent.shock, target, overrides, "")
    shock = staged_shock.model_copy(update={"shock_id": shock_content_id(staged_shock)})
    context.log.emit(ShockParsed(shock=shock, notes=[]))
    slots = [_magnitude_slot(s, shock.magnitude) for s in parent.slots]
    staged = parent.model_copy(update={"shock": shock})
    context.spec = next_version(staged, context.run_id, slots)
    return latest


def finish_fork(context: RunContext, parent_run_id: str, latest: ScenarioSpec) -> None:
    final = simulate(context, Stage.FINAL, 0, None)
    previous = parent_result(context, parent_run_id, latest)
    if previous is not None:
        emit_diff(context, previous, final)
    entry = context.kb.ledger_append(ledger_entry(context, final))
    context.log.emit(
        RunDone(
            final_version=final.snapshot.version,
            ledger_id=entry.ledger_id,
            cost_usd=context.measured_usd(),
            duration_s=context.clock.monotonic() - context.started,
            searches=0,
            unfilled_slot_ids=list(final.snapshot.meta.unfilled_slot_ids),
        )
    )
