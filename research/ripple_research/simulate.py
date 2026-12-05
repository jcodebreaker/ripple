from collections.abc import Sequence
from dataclasses import dataclass

from ripple_contracts.enums import Stage
from ripple_contracts.models import ScenarioSpec, SimDiff, SimSnapshot, Snapshot
from ripple_contracts.results import SimResult
from ripple_research.context import RunContext

RESEARCH_SKIPPED = "research_skipped"


@dataclass(frozen=True)
class Shown:
    spec: ScenarioSpec
    snapshot: Snapshot


@dataclass(frozen=True)
class Simulated(Shown):
    result: SimResult


def patch_meta(context: RunContext, snapshot: Snapshot, flags: Sequence[str]) -> Snapshot:
    merged = [*snapshot.meta.flags, *(f for f in flags if f not in snapshot.meta.flags)]
    meta = snapshot.meta.model_copy(update={"research_mode": context.mode, "flags": merged})
    return snapshot.model_copy(update={"meta": meta})


def emit_diff(context: RunContext, previous: Shown, current: Shown) -> None:
    changes = context.viewer.diff(previous.spec, previous.snapshot, current.spec, current.snapshot)
    context.log.emit(
        SimDiff(
            from_version=previous.snapshot.version,
            to_version=current.snapshot.version,
            changes=changes,
        )
    )


def simulate(
    context: RunContext,
    stage: Stage,
    version: int,
    previous: Shown | None,
    flags: Sequence[str] = (),
) -> Simulated:
    spec = context.working_spec()
    context.kb.save_spec(spec)
    runs = context.settings.final_runs if stage == Stage.FINAL else context.settings.v0_runs
    before = previous.snapshot if previous is not None else None
    result = context.engine.simulate(spec, stage, runs)
    raw = context.viewer.snapshot(spec, result, version, before, context.engine.version)
    snapshot = patch_meta(context, raw, flags)
    context.kb.save_snapshot(snapshot)
    context.log.emit(SimSnapshot(snapshot=snapshot))
    current = Simulated(spec, snapshot, result)
    if previous is not None:
        emit_diff(context, previous, current)
    return current
