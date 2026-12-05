import json
import sqlite3
from contextlib import closing
from pathlib import Path

from ripple_data.errors import DataError
from ripple_data.killtest.blocks import frozen_block
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.holdout_file import HOLDOUT_FILE
from ripple_data.killtest.models import Options
from ripple_data.killtest.placebo import PLACEBO_DRAWS, placebo_mappings
from ripple_data.killtest.report import block_json
from ripple_testing.goldens.core import Json, as_json
from ripple_testing.goldens.world import copy_database, open_world

HOLDOUT_GRAPH_FILE = "kill_test_holdout_graph.json"
CURRENT_EDGE = (
    "UPDATE edge SET p_exists = ?, inferred = ? WHERE edge_id = ? AND superseded_at IS NULL"
)


def scored_edges(report_dir: Path) -> list[dict[str, object]]:
    body = json.loads((report_dir / HOLDOUT_GRAPH_FILE).read_text("utf-8"))
    edges = body.get("edges") if isinstance(body, dict) else None
    if not isinstance(edges, list):
        raise DataError(f"{HOLDOUT_GRAPH_FILE} has no list of edges")
    return [e for e in edges if isinstance(e, dict)]


def apply_scored_edges(db_copy: Path, report_dir: Path) -> None:
    with closing(sqlite3.connect(db_copy)) as connection, connection:
        for edge in scored_edges(report_dir):
            values = (
                float(str(edge["p_exists"])),
                int(edge["inferred"] is True),
                str(edge["edge_id"]),
            )
            if connection.execute(CURRENT_EDGE, values).rowcount != 1:
                raise DataError(f"{edge['edge_id']} has no single current version")


def stored_holdout(report_dir: Path) -> Json:
    stored: Json = json.loads((report_dir / HOLDOUT_FILE).read_text("utf-8"))
    return stored


def rescored_holdout(db_path: Path, seed_dir: Path, report_dir: Path, work: Path) -> Json:
    db_copy = copy_database(db_path, work)
    apply_scored_edges(db_copy, report_dir)
    world = open_world(db_copy, seed_dir, report_dir)
    try:
        days = world.development_days
        fit = fit_all(days, world.source.graph(Options().alpha))
        mappings = placebo_mappings(world.ids, world.hubs, PLACEBO_DRAWS)
        block = frozen_block("holdout", world.holdout, days, world.source, mappings)
        return {
            "kappa": {
                name: {"mu": mu, "sigma": fit.kappa_se[name], "n_obs": fit.kappa_n[name]}
                for name, mu in fit.kappa.items()
            },
            "block": as_json(block_json(block)),
        }
    finally:
        world.kb.close()
