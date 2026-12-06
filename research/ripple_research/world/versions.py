from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import Assumption, AssumptionOption
from ripple_contracts.world import (
    FEATURES,
    WHOLE_MARKET,
    Contrasts,
    EventType,
    Region,
    Scope,
    VersionKind,
    VersionRef,
    WorldEvent,
    with_event_id,
)
from ripple_research.world.gazetteer import actor_names
from ripple_research.world.wording import (
    CONTRAST_LABEL,
    CONTRASTS_LABEL,
    EVENT_TYPE_LABEL,
    FOCUS_LABEL,
    NOTE_NO_CONTRAST,
    SCOPE_ASSUMPTION_LABEL,
    SCOPE_LABEL,
    TYPE_LABEL,
    WHOLE_MARKET_LABEL,
    default_note,
    event_title,
    feature_label,
    kind_name,
    option_label,
    version_name,
    version_sentence,
)

type Steps = Mapping[str, int]
type Shifts = Mapping[EventType, Mapping[VersionKind, Steps]]

CONTRAST_KINDS: tuple[VersionKind, ...] = (VersionKind.ESCALATION, VersionKind.DE_ESCALATION)
CONTRAST_SIGN: Mapping[VersionKind, int] = {
    VersionKind.ESCALATION: 1,
    VersionKind.DE_ESCALATION: -1,
}
WANTED: Mapping[Contrasts, tuple[VersionKind, ...]] = {
    Contrasts.BOTH: CONTRAST_KINDS,
    Contrasts.ESCALATION: (VersionKind.ESCALATION,),
    Contrasts.DE_ESCALATION: (VersionKind.DE_ESCALATION,),
    Contrasts.NONE: (),
}
PLACEHOLDER_EVENT_ID = ""
FIXED_KEYS = ("event_type", "contrasts", "scope", "focus")


@dataclass(frozen=True)
class Facts:
    question: str
    actors: tuple[str, ...]
    region: Region
    named_targets: tuple[str, ...]
    type_options: tuple[EventType, ...]
    focus_options: tuple[tuple[str, str], ...]
    as_of: date


@dataclass(frozen=True)
class Choices:
    event_type: EventType
    features: Mapping[str, str]
    contrasts: Contrasts
    scope: Scope
    focus: str


def shifts_problem(shifts: Shifts) -> str | None:
    missing = sorted(t.value for t in EventType if t not in shifts)
    if missing:
        return f"contrast shifts missing for {missing}"
    for event_type, kinds in shifts.items():
        if set(kinds) != set(CONTRAST_KINDS):
            return f"{event_type} needs exactly escalation and de_escalation shifts"
        for kind, steps in kinds.items():
            if not steps:
                return f"{event_type} {kind} shifts nothing"
            unknown = sorted(set(steps) - set(FEATURES[event_type]))
            if unknown:
                return f"{event_type} {kind} names unknown features {unknown}"
            wrong = sorted(f for f, s in steps.items() if s * CONTRAST_SIGN[kind] <= 0)
            if wrong:
                return f"{event_type} {kind} steps point the wrong way for {wrong}"
    return None


def parse_shifts[K: str, L: str](data: Mapping[K, Mapping[L, Mapping[str, int]]]) -> Shifts:
    table: dict[EventType, dict[VersionKind, dict[str, int]]] = {}
    for type_key, kinds in data.items():
        parsed: dict[VersionKind, dict[str, int]] = {}
        for kind_key, steps in kinds.items():
            if any(type(step) is not int for step in steps.values()):
                raise ValueError(f"shifts for {type_key} {kind_key} map features to whole steps")
            parsed[VersionKind(kind_key)] = dict(steps)
        table[EventType(type_key)] = parsed
    problem = shifts_problem(table)
    if problem is not None:
        raise ValueError(problem)
    return table


def shifted(event_type: EventType, features: Mapping[str, str], steps: Steps) -> dict[str, str]:
    out = dict(features)
    for name, step in steps.items():
        values = FEATURES[event_type][name].values
        index = values.index(features[name]) + step
        out[name] = values[min(max(index, 0), len(values) - 1)]
    return out


def build_versions(
    event_type: EventType, features: Mapping[str, str], contrasts: Contrasts, shifts: Shifts
) -> tuple[list[VersionRef], list[str]]:
    yours_name = version_name(event_type, features)
    versions = [
        VersionRef(
            version_id=VersionKind.YOURS.value,
            kind=VersionKind.YOURS,
            name=yours_name,
            sentence=version_sentence(event_type, features),
            features=dict(features),
        )
    ]
    notes: list[str] = []
    for kind in WANTED[contrasts]:
        moved = shifted(event_type, features, shifts[event_type][kind])
        if moved == dict(features):
            notes.append(NOTE_NO_CONTRAST[kind])
            continue
        name = version_name(event_type, moved)
        versions.append(
            VersionRef(
                version_id=kind.value,
                kind=kind,
                name=kind_name(kind, name) if name == yours_name else name,
                sentence=version_sentence(event_type, moved),
                features=moved,
            )
        )
    return sorted(versions, key=lambda v: v.version_id), notes


def _assumption(key: str, label: str, options: Sequence[tuple[str, str]], value: str) -> Assumption:
    return Assumption(
        key=key,
        label=label,
        options=[AssumptionOption(value=v, label=text) for v, text in options],
        value=value,
    )


def build_assumptions(facts: Facts, choices: Choices) -> list[Assumption]:
    event_type = choices.event_type
    types = [(t.value, TYPE_LABEL[t]) for t in facts.type_options]
    out = [_assumption("event_type", EVENT_TYPE_LABEL, types, event_type.value)]
    for name, feature in FEATURES[event_type].items():
        options = [(v, option_label(event_type, name, v)) for v in feature.values]
        out.append(_assumption(name, feature_label(name), options, choices.features[name]))
    contrasts = [(c.value, CONTRAST_LABEL[c]) for c in Contrasts]
    out.append(_assumption("contrasts", CONTRASTS_LABEL, contrasts, choices.contrasts.value))
    scopes = [(s.value, SCOPE_LABEL[s]) for s in Scope]
    out.append(_assumption("scope", SCOPE_ASSUMPTION_LABEL, scopes, choices.scope.value))
    focus = [(WHOLE_MARKET, WHOLE_MARKET_LABEL), *facts.focus_options]
    out.append(_assumption("focus", FOCUS_LABEL, focus, choices.focus))
    return out


def assemble_event(facts: Facts, choices: Choices, shifts: Shifts) -> tuple[WorldEvent, list[str]]:
    versions, notes = build_versions(
        choices.event_type, choices.features, choices.contrasts, shifts
    )
    event = WorldEvent(
        event_id=PLACEHOLDER_EVENT_ID,
        event_type=choices.event_type,
        actors=sorted(facts.actors),
        region=facts.region,
        features=dict(choices.features),
        question=facts.question,
        title=event_title(choices.event_type, actor_names(sorted(facts.actors)), facts.region),
        scope_hint=choices.scope,
        named_targets=sorted(facts.named_targets),
        versions=versions,
        assumptions=build_assumptions(facts, choices),
        as_of=facts.as_of,
    )
    return with_event_id(event), notes


def _options(event: WorldEvent, key: str) -> list[AssumptionOption]:
    found = next((a for a in event.assumptions if a.key == key), None)
    if found is None:
        raise ValidationFailed(f"the event has no {key} assumption")
    return found.options


def _value(event: WorldEvent, overrides: Mapping[str, str], key: str) -> str:
    options = _options(event, key)
    current = next(a.value for a in event.assumptions if a.key == key)
    value = overrides.get(key, current)
    if value not in {o.value for o in options}:
        raise ValidationFailed(f"{value!r} is not an option for {key}")
    return value


def _new_type_features(
    event_type: EventType, overrides: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    features: dict[str, str] = {}
    notes: list[str] = []
    for name, feature in FEATURES[event_type].items():
        given = overrides.get(name)
        if given is not None and given in feature.values:
            features[name] = given
        else:
            features[name] = feature.default
            notes.append(default_note(event_type, name, feature.default))
    return features, notes


def _same_type_features(event: WorldEvent, overrides: Mapping[str, str]) -> dict[str, str]:
    features = dict(event.features)
    for name, feature in FEATURES[event.event_type].items():
        if name in overrides:
            if overrides[name] not in feature.values:
                raise ValidationFailed(f"{overrides[name]!r} is not an option for {name}")
            features[name] = overrides[name]
    return features


def reread(
    event: WorldEvent, overrides: Mapping[str, str], shifts: Shifts
) -> tuple[WorldEvent, list[str]]:
    event_type = EventType(_value(event, overrides, "event_type"))
    known = set(FIXED_KEYS) | set(FEATURES[event_type]) | set(FEATURES[event.event_type])
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValidationFailed(f"unknown assumptions {unknown}")
    notes: list[str] = []
    if event_type is event.event_type:
        features = _same_type_features(event, overrides)
    else:
        features, notes = _new_type_features(event_type, overrides)
    focus_options = tuple(
        (o.value, o.label) for o in _options(event, "focus") if o.value != WHOLE_MARKET
    )
    facts = Facts(
        question=event.question,
        actors=tuple(event.actors),
        region=event.region,
        named_targets=tuple(event.named_targets),
        type_options=tuple(EventType(o.value) for o in _options(event, "event_type")),
        focus_options=focus_options,
        as_of=event.as_of,
    )
    choices = Choices(
        event_type=event_type,
        features=features,
        contrasts=Contrasts(_value(event, overrides, "contrasts")),
        scope=Scope(_value(event, overrides, "scope")),
        focus=_value(event, overrides, "focus"),
    )
    rebuilt, version_notes = assemble_event(facts, choices, shifts)
    return rebuilt, [*notes, *version_notes]


def override_event(event: WorldEvent, overrides: Mapping[str, str], shifts: Shifts) -> WorldEvent:
    return reread(event, overrides, shifts)[0]
