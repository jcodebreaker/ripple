import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from ripple_contracts.settings import Settings
from ripple_data.factory import open_sqlite_kb
from ripple_data.kb.store import SqliteKB
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.dataset import Candidate, DaySets, HubDayBuilder, Observed
from ripple_data.killtest.holdout_file import HOLDOUT_FILE
from ripple_data.killtest.models import DayObs
from ripple_data.killtest.runner import holdout_candidates
from ripple_data.market.prices import load_panel
from ripple_data.seeding.files import SeedFiles

SQLITE_SUFFIXES = ("", "-wal", "-shm")


@dataclass(frozen=True)
class World:
    kb: SqliteKB
    ids: list[str]
    hubs: set[str]
    builder: HubDayBuilder
    sets: DaySets
    development: Observed
    stored_holdout: list[Candidate]
    holdout: Observed
    source: GraphSource

    @property
    def development_days(self) -> list[DayObs]:
        return self.development.days

    @property
    def holdout_days(self) -> list[DayObs]:
        return self.holdout.days


def copy_database(db_path: Path, work: Path) -> Path:
    for suffix in SQLITE_SUFFIXES:
        source = db_path.with_name(db_path.name + suffix)
        if source.is_file():
            shutil.copy2(source, work / source.name)
    return work / db_path.name


def stored_holdout_days(report_dir: Path) -> list[Candidate]:
    text = (report_dir / HOLDOUT_FILE).read_text("utf-8")
    stored: dict[str, object] = json.loads(text)
    return holdout_candidates(stored)


def open_world(db_copy: Path, seed_dir: Path, report_dir: Path) -> World:
    settings = Settings(_env_file=None, db_path=db_copy, docs_dir=db_copy.parent / "docs")
    kb = open_sqlite_kb(settings)
    entities = kb.list_entities()
    ids = [e.entity_id for e in entities]
    builder = HubDayBuilder(load_panel(kb.market), entities, SeedFiles(seed_dir).earnings_days())
    sets = builder.day_sets()
    stored = stored_holdout_days(report_dir)
    return World(
        kb=kb,
        ids=ids,
        hubs={e.entity_id for e in entities if e.is_hub},
        builder=builder,
        sets=sets,
        development=builder.observe_all(sets.development),
        stored_holdout=stored,
        holdout=builder.observe_all(stored),
        source=GraphSource(ids, kb.edges_between(ids)),
    )
