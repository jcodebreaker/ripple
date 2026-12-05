import re

from ripple_contracts.enums import Onset, ShockClass, Successor
from ripple_contracts.hashing import shock_content_id
from ripple_contracts.models import Assumption, AssumptionOption, Entity, Shock
from ripple_contracts.protocols import KnowledgeBase
from ripple_testing.app.fixture_spec import priced_in_for

KEY_PERSON_WORDS = (
    "ceo",
    "chief executive",
    "founder",
    "leaves",
    "left",
    "resigns",
    "steps down",
    "departure",
)
CUT_VERBS = ("cut", "cuts", "reduce", "slash")
CUT_OBJECTS = ("capex", "spending", "spend", "orders")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
FRACTION = re.compile(r"[01](?:\.\d+)?")
DEFAULT_CUT = 0.20
PRICED_IN_PRIOR = 0.05
MAGNITUDE_OPTIONS = (("0.10", "10%"), ("0.20", "20%"), ("0.30", "30%"))
ONSET_KEY_PERSON = (("sudden", "Suddenly"), ("planned", "As planned"))
ONSET_SPEND_CUT = (("sudden", "Suddenly"), ("planned", "Guided ahead"))
SUCCESSOR_OPTIONS = (("insider", "Insider"), ("outsider", "Outsider"))


def _has_word(text: str, word: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text) is not None


def _names(entity: Entity) -> list[str]:
    return [entity.name, entity.short_name, entity.ticker, *entity.aliases]


def _first_mention(text: str, entity: Entity) -> int:
    folded = text.casefold()
    spots = [folded.find(n.casefold()) for n in _names(entity)]
    return min((s for s in spots if s >= 0), default=len(folded))


def classify(question: str) -> ShockClass | None:
    text = question.casefold()
    if any(_has_word(text, w) for w in KEY_PERSON_WORDS):
        return ShockClass.KEY_PERSON_DEPARTURE
    has_verb = any(_has_word(text, w) for w in CUT_VERBS)
    if has_verb and any(_has_word(text, w) for w in CUT_OBJECTS):
        return ShockClass.CUSTOMER_SPEND_CUT
    return None


def magnitude_of(question: str) -> float:
    match = PERCENT.search(question)
    if match is None:
        return DEFAULT_CUT
    return min(1.0, max(0.0, float(match.group(1)) / 100.0))


def _assumption(
    key: str, label: str, value: str, options: tuple[tuple[str, str], ...]
) -> Assumption:
    chosen = [AssumptionOption(value=v, label=t) for v, t in options]
    if value not in {o.value for o in chosen}:
        chosen.append(AssumptionOption(value=value, label=f"{round(float(value) * 100)}%"))
    return Assumption(key=key, label=label, options=chosen, value=value)


def _cut_value(magnitude: float) -> str:
    return f"{magnitude:.2f}"


def assumptions_for(shock: Shock) -> list[Assumption]:
    onset = shock.onset.value
    if shock.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        successor = (shock.successor or Successor.INSIDER).value
        return [
            _assumption("onset", "CEO leaves", onset, ONSET_KEY_PERSON),
            _assumption("successor", "Successor", successor, SUCCESSOR_OPTIONS),
        ]
    magnitude = _cut_value(shock.magnitude or DEFAULT_CUT)
    return [
        _assumption("magnitude", "Cut size", magnitude, MAGNITUDE_OPTIONS),
        _assumption("onset", "Announced", onset, ONSET_SPEND_CUT),
    ]


def _features(shock: Shock, target: Entity) -> dict[str, str]:
    if shock.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        successor = (shock.successor or Successor.INSIDER).value
        founder = "yes" if target.founder_led else "no"
        return {"onset": shock.onset.value, "successor": successor, "founder": founder}
    size = "large" if (shock.magnitude or 0.0) >= 0.15 else "small"
    return {"onset": shock.onset.value, "size": size}


def _title(shock_class: ShockClass, target: Entity, magnitude: float) -> tuple[str, str]:
    if shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        return f"What if {target.short_name}'s CEO left?", "Leadership shocks"
    percent = round(magnitude * 100)
    return f"What if {target.short_name} cut spending by {percent}%?", "Spending shocks"


def finish_shock(shock: Shock, target: Entity) -> Shock:
    staged = shock.model_copy(update={"features": _features(shock, target)})
    priced = staged.model_copy(
        update={"assumptions": assumptions_for(staged), "priced_in_prior": priced_in_for(staged)}
    )
    return priced.model_copy(update={"shock_id": shock_content_id(priced)})


def parse_question(question: str, kb: KnowledgeBase) -> Shock | None:
    shock_class = classify(question)
    matches = kb.resolve_entity(question)
    if shock_class is None or not matches:
        return None
    target = min(matches, key=lambda e: (_first_mention(question, e), e.entity_id))
    is_cut = shock_class == ShockClass.CUSTOMER_SPEND_CUT
    magnitude = magnitude_of(question) if is_cut else None
    title, category = _title(shock_class, target, magnitude or 0.0)
    shock = Shock(
        shock_id="",
        shock_class=shock_class,
        target_id=target.entity_id,
        question=question,
        title=title,
        category=category,
        onset=Onset.SUDDEN,
        successor=None if is_cut else Successor.INSIDER,
        magnitude=magnitude,
        priced_in_prior=PRICED_IN_PRIOR,
        features={},
        assumptions=[],
        as_of=kb.market_state([target.entity_id])[0].as_of,
    )
    return finish_shock(shock, target)


def _override(shock: Shock, key: str, value: str) -> Shock:
    if key == "onset" and value in {o.value for o in Onset}:
        return shock.model_copy(update={"onset": Onset(value)})
    if key == "successor" and value in {s.value for s in Successor}:
        return shock.model_copy(update={"successor": Successor(value)})
    is_cut = shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT
    if key == "magnitude" and is_cut and FRACTION.fullmatch(value):
        return shock.model_copy(update={"magnitude": min(1.0, float(value))})
    return shock


def apply_overrides(shock: Shock, overrides: dict[str, str], target: Entity) -> Shock:
    updated = shock
    for key in sorted(overrides):
        updated = _override(updated, key, overrides[key])
    title, _ = _title(updated.shock_class, target, updated.magnitude or 0.0)
    return finish_shock(updated.model_copy(update={"title": title}), target)
