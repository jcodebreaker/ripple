import hashlib
import json
from pathlib import Path

from ripple_data.errors import DataError
from ripple_testing.goldens.core import Json, differences, render
from ripple_testing.goldens.killtest import digests

DATASETS = ("development", "holdout", "forward")
SECTIONS = ("arms", "variants")


def prediction_sections(outputs: Json) -> Json:
    if not isinstance(outputs, dict):
        return None
    found: dict[str, Json] = {}
    for dataset in DATASETS:
        part = outputs.get(dataset)
        found[dataset] = {k: part.get(k) for k in SECTIONS} if isinstance(part, dict) else None
    return found


def recording_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def freeze_recording(recording: Path, golden: Path, target: Path, record: Path) -> str:
    if target.exists():
        raise DataError(f"{target} exists: the pre-switch recording is frozen once")
    sections = prediction_sections(json.loads(recording.read_text("utf-8")))
    pinned = prediction_sections(json.loads(golden.read_text("utf-8")))
    if differences(pinned, digests(sections)):
        raise DataError(f"{recording} does not match the digests in {golden}")
    text = render(sections)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, "utf-8")
    found = recording_digest(text)
    record.write_text(render({"sha256": found}), "utf-8")
    return found
