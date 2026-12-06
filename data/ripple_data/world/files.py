import os
import tempfile
from datetime import date
from pathlib import Path

from ripple_contracts.world import Catalogue, EventLibrary
from ripple_data.seeding.light_names import LIGHT_NAMES_PATH, LightName, LightNames
from ripple_data.seeding.light_names import load_light_names as _load_light_names

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED_DIR = REPO_ROOT / "data" / "seed"
SEED_WORLD_DIR = SEED_DIR / "world"
CATALOGUE_FILE = SEED_WORLD_DIR / "catalogue.json"
LIGHT_NAMES_FILE = SEED_DIR / LIGHT_NAMES_PATH
EVENTS_FILE = SEED_WORLD_DIR / "events.json"
WORLD_DIR = REPO_ROOT / "var" / "world"
PRICE_START = date(2000, 1, 1)

__all__ = ["LightName", "LightNames"]


def load_catalogue(path: Path = CATALOGUE_FILE) -> Catalogue:
    return Catalogue.model_validate_json(path.read_text("utf-8"))


def load_library(path: Path = EVENTS_FILE) -> EventLibrary:
    return EventLibrary.model_validate_json(path.read_text("utf-8"))


def load_light_names(path: Path = LIGHT_NAMES_FILE) -> LightNames:
    return _load_light_names(path)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        Path(name).replace(path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
