from pathlib import Path

import pytest

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_engine import create_engine

FIXTURES = Path(__file__).parent / "fixtures"
SPEC_FILES = {
    ShockClass.KEY_PERSON_DEPARTURE: "spec_key_person_nvda.json",
    ShockClass.CUSTOMER_SPEND_CUT: "spec_spend_cut_msft.json",
}


def load_spec(shock_class: ShockClass) -> ScenarioSpec:
    text = (FIXTURES / SPEC_FILES[shock_class]).read_text(encoding="utf-8")
    return ScenarioSpec.model_validate_json(text)


@pytest.fixture(scope="session")
def key_spec() -> ScenarioSpec:
    return load_spec(ShockClass.KEY_PERSON_DEPARTURE)


@pytest.fixture(scope="session")
def cut_spec() -> ScenarioSpec:
    return load_spec(ShockClass.CUSTOMER_SPEND_CUT)


@pytest.fixture(scope="session", params=list(ShockClass))
def any_spec(request: pytest.FixtureRequest) -> ScenarioSpec:
    shock_class: ShockClass = request.param
    return load_spec(shock_class)


@pytest.fixture(scope="session")
def key_snapshot(key_spec: ScenarioSpec) -> Snapshot:
    return create_engine().simulate(key_spec, Stage.FINAL, 1, 2000)


@pytest.fixture(scope="session")
def cut_snapshot(cut_spec: ScenarioSpec) -> Snapshot:
    return create_engine().simulate(cut_spec, Stage.FINAL, 1, 2000)
