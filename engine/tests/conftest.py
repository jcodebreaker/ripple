import pytest

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_testing.specs import load_spec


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
