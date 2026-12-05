import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from ripple_app.main import create_app
from ripple_contracts.settings import Settings

if TYPE_CHECKING:
    from app_support import Runs

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    from app_support import fake_settings

    return fake_settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    from app_support import client_for

    with client_for(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def runs(client: TestClient) -> "Runs":
    from app_support import Runs

    return Runs(client)
