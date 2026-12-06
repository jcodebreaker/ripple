from datetime import date

from ripple_app.view.snapshot import compose
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import Onset, ShockClass, Stage, Successor
from ripple_contracts.models import (
    Assumption,
    AssumptionOption,
    ScenarioSpec,
    Shock,
    Snapshot,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_engine import create_engine
from ripple_testing.in_memory_kb import InMemoryKB

DEFAULT_RUN_ID = "run_000000000001"
DEFAULT_AS_OF = date(2026, 12, 4)
DEFAULT_TARGETS = {
    ShockClass.KEY_PERSON_DEPARTURE: "nvda",
    ShockClass.CUSTOMER_SPEND_CUT: "msft",
}
DEFAULT_CUT = 0.2


def _assumption(key: str, label: str, value: str, options: list[tuple[str, str]]) -> Assumption:
    return Assumption(
        key=key,
        label=label,
        options=[AssumptionOption(value=v, label=t) for v, t in options],
        value=value,
    )


def _key_person(target_id: str, name: str) -> Shock:
    question = f"What if {name}'s CEO left?"
    return Shock(
        shock_id=f"shk_{ShockClass.KEY_PERSON_DEPARTURE}_{target_id}",
        shock_class=ShockClass.KEY_PERSON_DEPARTURE,
        target_id=target_id,
        question=question,
        title=question,
        category="Leadership shocks",
        onset=Onset.SUDDEN,
        successor=Successor.UNNAMED,
        priced_in_prior=0.05,
        features={"onset": "sudden", "successor": "unnamed", "founder": "yes"},
        assumptions=[
            _assumption(
                "onset",
                "How it happens",
                "sudden",
                [("sudden", "Suddenly"), ("planned", "As planned")],
            )
        ],
        as_of=DEFAULT_AS_OF,
    )


def _spend_cut(target_id: str, name: str, magnitude: float) -> Shock:
    question = f"What if {name} cut data-center spending by {round(magnitude * 100)}%?"
    size = "large" if magnitude >= 0.15 else "small"
    return Shock(
        shock_id=f"shk_{ShockClass.CUSTOMER_SPEND_CUT}_{target_id}",
        shock_class=ShockClass.CUSTOMER_SPEND_CUT,
        target_id=target_id,
        question=question,
        title=question,
        category="Spending shocks",
        onset=Onset.SUDDEN,
        magnitude=magnitude,
        priced_in_prior=0.05,
        features={"onset": "sudden", "size": size},
        assumptions=[
            _assumption("size", "Size of the cut", size, [("small", "Small"), ("large", "Large")])
        ],
        as_of=DEFAULT_AS_OF,
    )


def make_shock(
    shock_class: ShockClass = ShockClass.KEY_PERSON_DEPARTURE,
    target_id: str | None = None,
    magnitude: float | None = None,
) -> Shock:
    target = target_id or DEFAULT_TARGETS[shock_class]
    name = InMemoryKB().get_entity(target).short_name
    if shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        return _key_person(target, name)
    return _spend_cut(target, name, DEFAULT_CUT if magnitude is None else magnitude)


def make_spec(
    shock: Shock | None = None,
    kb: KnowledgeBase | None = None,
    run_id: str = DEFAULT_RUN_ID,
) -> ScenarioSpec:
    chosen_kb = kb if kb is not None else InMemoryKB()
    built = create_engine().build_spec(shock or make_shock(), chosen_kb, run_id)
    return SnapshotViewer().label(built)


def make_snapshot(
    spec: ScenarioSpec | None = None,
    stage: Stage = Stage.FINAL,
    version: int = 1,
    n_runs: int = 2000,
    previous: Snapshot | None = None,
) -> Snapshot:
    chosen = spec or make_spec()
    engine = create_engine()
    result = engine.simulate(chosen, stage, n_runs)
    return compose(chosen, result, version, previous)
