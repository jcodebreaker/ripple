from collections.abc import Sequence
from typing import Protocol

from ripple_contracts.world import Channel, ChannelJudgement, WorldSpec, neutral_judgement
from ripple_data.errors import DataError
from ripple_data.worldreplay.inputs import ReplayInputs
from ripple_data.worldreplay.registration import RECORD_RULE, VERSION_ID
from ripple_engine import SHIPPED_WORLD_REGISTRY


class Assembler(Protocol):
    def __call__(self, inputs: ReplayInputs) -> Sequence[WorldSpec]: ...


class LeakError(DataError):
    pass


def default_judgements(inputs: ReplayInputs) -> list[ChannelJudgement]:
    reach = SHIPPED_WORLD_REGISTRY.default_reach(inputs.event.event_type)
    return [
        neutral_judgement(VERSION_ID, c, reach[c]) for c in sorted(Channel, key=lambda c: c.value)
    ]


def _event_problems(spec: WorldSpec, inputs: ReplayInputs) -> list[str]:
    event = inputs.left_out
    problems = []
    if spec.event != inputs.event:
        problems.append("the spec's event is not the inputs' replay event")
    if spec.version != inputs.event.version(VERSION_ID):
        problems.append(f"the spec's version is not the replay event's {VERSION_ID}")
    if spec.judgements != default_judgements(inputs):
        problems.append("the spec's judgements are not the registry's neutral offline defaults")
    if spec.event.event_type is not event.event_type or spec.version.features != event.features:
        problems.append("the spec does not replay the left-out event's type and features")
    if spec.record_rule != RECORD_RULE:
        problems.append("the spec's record rule is not the registered one")
    if spec.as_of != inputs.as_of:
        problems.append("the spec's as-of is not the inputs' as-of")
    return problems


def _left_out_problems(spec: WorldSpec, inputs: ReplayInputs) -> list[str]:
    k = inputs.left_out.event_id
    problems = []
    if any(a.event_id == k for a in spec.analogues):
        problems.append(f"{k} is an analogue of its own replay")
    if any(m.event_id == k for m in spec.channel_moves):
        problems.append(f"a channel move of {k} is in its own replay")
    for target in spec.targets:
        if any(e.event_id == k for e in target.record.entries):
            problems.append(f"{target.target_id} carries a record entry for {k}")
    return problems


def _strict_problems(spec: WorldSpec, inputs: ReplayInputs) -> list[str]:
    if inputs.strictly_before is None:
        return []
    first = inputs.left_out.first_session
    late = [] if inputs.as_of < first else ["as-of"]
    late += [m.event_id for m in spec.channel_moves if m.end_session >= first]
    late += [a.event_id for a in spec.analogues if a.first_session >= first]
    for target in spec.targets:
        late += [
            f"{target.target_id}:{e.event_id}"
            for e in target.record.entries
            if e.end_session >= first
        ]
        if target.sensitivity.window_end >= first:
            late.append(f"{target.target_id}:sensitivity")
    if not late:
        return []
    return [f"the main reading holds data ending on or after {first}: {late}"]


def _source_problems(spec: WorldSpec, inputs: ReplayInputs) -> list[str]:
    tables = inputs.tables
    problems = []
    if any(a not in inputs.library.events for a in spec.analogues):
        problems.append("an analogue is not in the inputs' library")
    if any(m not in tables.channel_moves for m in spec.channel_moves):
        problems.append("a channel move is not in the inputs' tables")
    if any(p not in tables.channel_priors for p in spec.channel_priors):
        problems.append("a channel prior is not in the inputs' tables")
    sensitivities = {s.target_id: s for s in tables.sensitivities}
    records = {r.target_id: r for r in tables.records}
    for target in spec.targets:
        if sensitivities.get(target.target_id) != target.sensitivity:
            problems.append(f"{target.target_id}'s sensitivity is not the inputs' one")
        own = records.get(target.target_id)
        entries = own.entries if own is not None else []
        if any(e not in entries for e in target.record.entries):
            problems.append(f"{target.target_id}'s record is not drawn from the inputs' one")
    return problems


def leaks(spec: WorldSpec, inputs: ReplayInputs) -> list[str]:
    return [
        *_event_problems(spec, inputs),
        *_left_out_problems(spec, inputs),
        *_strict_problems(spec, inputs),
        *_source_problems(spec, inputs),
    ]


def chosen_spec(specs: Sequence[WorldSpec], inputs: ReplayInputs) -> WorldSpec:
    ours = [s for s in specs if s.version.version_id == VERSION_ID]
    if len(ours) != 1:
        raise LeakError(f"the assembler must return one spec for version {VERSION_ID}")
    problems = leaks(ours[0], inputs)
    if problems:
        raise LeakError(f"{inputs.left_out.event_id} ({inputs.reading}): {'; '.join(problems)}")
    return ours[0]
