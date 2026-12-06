from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from ripple_contracts.protocols import JudgementStore
from ripple_data.errors import StorageConflictError
from ripple_data.kb.store import SqliteKB
from ripple_testing import InMemoryKB
from ripple_testing.data_judged import HUB, hub_day_pack, judged_set, true_readings, world_edges


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[JudgementStore]:
    if request.param == "memory":
        yield InMemoryKB()
        return
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    yield kb
    kb.close()


def test_judgement_sets_are_append_only_and_found_by_spec(store: JudgementStore) -> None:
    edges = world_edges()
    pack = hub_day_pack(HUB, date(2027, 1, 4), edges)
    first = judged_set(pack, true_readings(edges))
    later = first.model_copy(update={"cost_usd": 0.0})
    other = judged_set(hub_day_pack(HUB, date(2027, 1, 5), edges), {})
    store.save_judgement_set(first, pack, "spec-a")
    store.save_judgement_set(later, pack, "spec-b")
    store.save_judgement_set(other, pack, "spec-a")
    assert store.load_judgement_set(first.key) == first
    assert store.judgement_set_for_spec("spec-a") == first
    assert store.judgement_set_for_spec("spec-b") == first
    assert store.load_judgement_set(other.key) == other
    assert store.load_judgement_set("jdg_missing") is None
    assert store.judgement_set_for_spec("spec-missing") is None


def test_sqlite_refuses_to_rewrite_a_judgement_set(tmp_path: Path) -> None:
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    edges = world_edges()
    pack = hub_day_pack(HUB, date(2027, 1, 4), edges)
    kb.save_judgement_set(judged_set(pack, true_readings(edges)), pack, "spec-a")
    for statement in (
        "UPDATE judgement_set SET set_json = '{}'",
        "DELETE FROM judgement_set",
        "UPDATE judgement_spec SET key = 'x'",
        "DELETE FROM judgement_spec",
    ):
        with pytest.raises(StorageConflictError):
            kb.database.execute(statement)
    kb.close()
