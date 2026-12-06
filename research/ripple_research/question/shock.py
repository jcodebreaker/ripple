from collections.abc import Mapping
from datetime import date

from ripple_contracts.enums import Onset, ShockClass, Successor
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.models import Assumption, AssumptionOption, Entity, Shock
from ripple_research.question.parse import ParsedQuestion

PRICED_IN_PRIOR = 0.05
SMALL_CUT = 0.15
CATEGORIES = {
    ShockClass.KEY_PERSON_DEPARTURE: "Leadership shocks",
    ShockClass.CUSTOMER_SPEND_CUT: "Spending shocks",
}
ONSET_OPTIONS = {
    ShockClass.KEY_PERSON_DEPARTURE: (("sudden", "Suddenly"), ("planned", "As planned")),
    ShockClass.CUSTOMER_SPEND_CUT: (("sudden", "Suddenly"), ("planned", "Guided ahead")),
}
ONSET_LABELS = {
    ShockClass.KEY_PERSON_DEPARTURE: "CEO leaves",
    ShockClass.CUSTOMER_SPEND_CUT: "Announced",
}
SUCCESSOR_OPTIONS = (("insider", "Insider"), ("outsider", "Outsider"))
CUT_OPTIONS = (0.10, 0.20, 0.30)


def percent_label(magnitude: float) -> str:
    return f"{round(magnitude * 100, 2):g}%"


def magnitude_value(magnitude: float) -> str:
    return f"{magnitude:.2f}" if round(magnitude, 2) == magnitude else f"{magnitude:g}"


def _assumption(key: str, label: str, options: Mapping[str, str], value: str) -> Assumption:
    return Assumption(
        key=key,
        label=label,
        options=[AssumptionOption(value=v, label=t) for v, t in options.items()],
        value=value,
    )


def _cut_options(magnitude: float) -> dict[str, str]:
    values = sorted({*CUT_OPTIONS, magnitude})
    return {magnitude_value(v): percent_label(v) for v in values}


def _assumptions(parsed: ParsedQuestion) -> list[Assumption]:
    kind = parsed.shock_class
    onset = _assumption("onset", ONSET_LABELS[kind], dict(ONSET_OPTIONS[kind]), parsed.onset.value)
    if kind == ShockClass.KEY_PERSON_DEPARTURE:
        successor = (parsed.successor or Successor.INSIDER).value
        return [onset, _assumption("successor", "Successor", dict(SUCCESSOR_OPTIONS), successor)]
    magnitude = parsed.magnitude or 0.0
    cut = _assumption("magnitude", "Cut size", _cut_options(magnitude), magnitude_value(magnitude))
    return [cut, onset]


def _features(parsed: ParsedQuestion) -> dict[str, str]:
    if parsed.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        return {
            "onset": parsed.onset.value,
            "successor": (parsed.successor or Successor.INSIDER).value,
            "founder": "yes" if parsed.target.founder_led else "no",
        }
    size = "small" if (parsed.magnitude or 0.0) < SMALL_CUT else "large"
    return {"onset": parsed.onset.value, "size": size}


def _title(parsed: ParsedQuestion) -> str:
    short = parsed.target.short_name
    if parsed.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        return f"What if {short}'s CEO left?"
    return f"What if {short} cut spending by {percent_label(parsed.magnitude or 0.0)}?"


def build_shock(shock_id: str, question: str, parsed: ParsedQuestion, as_of: date) -> Shock:
    return Shock(
        shock_id=shock_id,
        shock_class=parsed.shock_class,
        target_id=parsed.target.entity_id,
        question=question,
        title=_title(parsed),
        category=CATEGORIES[parsed.shock_class],
        onset=parsed.onset,
        successor=parsed.successor,
        magnitude=parsed.magnitude,
        priced_in_prior=PRICED_IN_PRIOR,
        features=_features(parsed),
        assumptions=_assumptions(parsed),
        as_of=as_of,
    )


def _override_magnitude(value: str) -> float:
    try:
        magnitude = float(value)
    except ValueError as error:
        raise ValidationFailed(f"cut size {value!r} is not a number") from error
    if not 0.0 < magnitude <= 1.0:
        raise ValidationFailed("the cut size must be between 0 and 1")
    return magnitude


def apply_overrides(
    shock: Shock, target: Entity, overrides: Mapping[str, str], shock_id: str
) -> Shock:
    known = {a.key: {o.value for o in a.options} for a in shock.assumptions}
    for key, value in overrides.items():
        if key not in known:
            raise ValidationFailed(f"unknown assumption {key}")
        if key != "magnitude" and value not in known[key]:
            raise ValidationFailed(f"{value!r} is not an option for {key}")
    successor = overrides.get("successor")
    magnitude = overrides.get("magnitude")
    parsed = ParsedQuestion(
        shock_class=ShockClass(shock.shock_class),
        target=target,
        onset=Onset(overrides.get("onset", shock.onset.value)),
        successor=Successor(successor) if successor else shock.successor,
        magnitude=_override_magnitude(magnitude) if magnitude else shock.magnitude,
    )
    return build_shock(shock_id, shock.question, parsed, shock.as_of)
