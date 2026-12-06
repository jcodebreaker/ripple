from collections.abc import Sequence

from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import Edge, EventRecord, ScenarioSpec, Slot
from ripple_research.state.context import RunContext


def rehash(spec: ScenarioSpec) -> ScenarioSpec:
    return spec.model_copy(update={"input_hash": spec_input_hash(spec)})


def next_version(
    spec: ScenarioSpec,
    run_id: str,
    slots: Sequence[Slot] | None = None,
    events: Sequence[EventRecord] | None = None,
    edges: Sequence[Edge] | None = None,
) -> ScenarioSpec:
    version = spec.spec_version + 1
    staged = spec.model_copy(
        update={
            "spec_version": version,
            "spec_id": f"{run_id}:s{version}",
            "run_id": run_id,
            "slots": list(spec.slots if slots is None else slots),
            "events": list(spec.events if events is None else events),
            "edges": list(spec.edges if edges is None else edges),
        }
    )
    return rehash(staged)


def replace_slots(spec: ScenarioSpec, changed: Sequence[Slot]) -> list[Slot]:
    by_id = {s.slot_id: s for s in changed}
    return [by_id.get(s.slot_id, s) for s in spec.slots]


def commit_spec(context: RunContext, spec: ScenarioSpec) -> ScenarioSpec:
    committed = next_version(spec, context.run_id)
    context.kb.save_spec(committed)
    context.spec = committed
    return committed


def adopt_spec(context: RunContext, spec: ScenarioSpec) -> ScenarioSpec:
    if spec.spec_version > context.working_spec().spec_version:
        return save_first_spec(context, spec)
    return commit_spec(context, spec)


def save_first_spec(context: RunContext, spec: ScenarioSpec) -> ScenarioSpec:
    saved = rehash(spec)
    context.kb.save_spec(saved)
    context.spec = saved
    return saved
