from collections.abc import Iterator
from pathlib import Path

import pytest

from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.testing import InMemoryKB
from ripple_contracts.testing.mini_kb import load_mini_kb
from ripple_data.factor_model import PricePanel
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.testing import load_mini_into, synthetic_closes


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
