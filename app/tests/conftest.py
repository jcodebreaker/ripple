import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_contracts.settings import Settings
from ripple_testing import make_snapshot
from ripple_testing.specs import load_spec

if TYPE_CHECKING:
    from app_support import Runs

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    from app_support import fake_settings

    return fake_settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    from app_support import client_for, fake_app

    with client_for(fake_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def runs(client: TestClient) -> "Runs":
    from app_support import Runs

    return Runs(client)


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
    return make_snapshot(key_spec, Stage.FINAL, 1, 2000)


@pytest.fixture(scope="session")
def cut_snapshot(cut_spec: ScenarioSpec) -> Snapshot:
    return make_snapshot(cut_spec, Stage.FINAL, 1, 2000)
