from collections.abc import Iterator
from pathlib import Path

import pytest

from ripple_contracts.protocols import KnowledgeBase
from ripple_data.factor_model import PricePanel
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_testing import InMemoryKB
from ripple_testing.data import load_mini_into, synthetic_closes
from ripple_testing.goldens.database import frozen_database_problem
from ripple_testing.mini_kb import load_mini_kb

REPO = Path(__file__).resolve().parents[2]
FROZEN_DATABASE = REPO / "var" / "goldens" / "ripple.db"
FROZEN_DATABASE_RECORD = Path(__file__).parent / "goldens" / "killtest_database.json"


@pytest.fixture
def mini_sqlite(tmp_path: Path) -> Iterator[SqliteKB]:
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    yield kb
    kb.close()


@pytest.fixture(params=["memory", "sqlite"])
def any_kb(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[KnowledgeBase]:
    if request.param == "memory":
        yield InMemoryKB()
        return
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    load_mini_into(kb, load_mini_kb())
    yield kb
    kb.close()


@pytest.fixture
def panel() -> PricePanel:
    return PricePanel(synthetic_closes({"AAA": 1.5, "BBB": 0.5, "2330.TW": 1.0}))


@pytest.fixture
def frozen_database(update_goldens: bool) -> Path:
    if not FROZEN_DATABASE.is_file():
        pytest.skip("var/goldens/ripple.db is absent: local-only; make golden-update creates it")
    problem = frozen_database_problem(FROZEN_DATABASE, FROZEN_DATABASE_RECORD, update_goldens)
    if problem is not None:
        pytest.fail(problem)
    return FROZEN_DATABASE
