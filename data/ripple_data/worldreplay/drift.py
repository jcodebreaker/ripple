import json
import math
from pathlib import Path

from ripple_data.errors import DataError
from ripple_data.killtest.markdown import as_dict, as_list
from ripple_data.worldreplay.freeze import file_sha1
from ripple_data.worldreplay.metrics import metric_keys
from ripple_data.worldreplay.registration import DRIFT_TOLERANCE, REGISTRATION, Arm, Reading

type Json = dict[str, object]

STABLE, MOVED = "stable", "moved"


def tolerance(key: str) -> float | None:
    family = key.rsplit("_", 1)[0]
    for name, limit in DRIFT_TOLERANCE.items():
        if family == name or family.startswith(f"{name}_ring"):
            return limit
    return None


def load_frozen_report(path: Path, sha1: str) -> Json:
    if not path.is_file():
        raise DataError(f"{path} is missing")
    found = file_sha1(path)
    if found != sha1:
        raise DataError(f"{path} has sha1 {found}, not the pinned {sha1}")
    try:
        body = json.loads(path.read_text("utf-8"))
    except ValueError as error:
        raise DataError(f"{path} is not readable JSON: {error}") from error
    if not isinstance(body, dict) or body.get("registration") != REGISTRATION:
        raise DataError(f"{path} is not a {REGISTRATION} report")
    return body


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _events(body: Json) -> set[str]:
    return {str(as_dict(r).get("event_id")) for r in as_list(body.get("events"))}


def _moved(reading: Reading, old: Json, new: Json) -> list[Json]:
    found: list[Json] = []
    for arm in Arm:
        before, after = as_dict(old.get(arm.value)), as_dict(new.get(arm.value))
        for key in metric_keys():
            limit = tolerance(key)
            a, b = _number(before.get(key)), _number(after.get(key))
            if limit is None or a == b:
                continue
            if a is None or b is None or not math.isclose(a, b, abs_tol=limit):
                found.append(
                    {
                        "reading": reading.value,
                        "arm": arm.value,
                        "metric": key,
                        "frozen": a,
                        "new": b,
                        "tolerance": limit,
                    }
                )
    return found


def drift(frozen: Json, new: Json) -> Json:
    if frozen.get("registration_sha256") != new.get("registration_sha256"):
        raise DataError("the two reports were scored under different registrations")
    moved: list[Json] = []
    added: Json = {}
    removed: Json = {}
    for reading in Reading:
        old_body = as_dict(as_dict(frozen.get("readings")).get(reading.value))
        new_body = as_dict(as_dict(new.get("readings")).get(reading.value))
        moved += _moved(reading, as_dict(old_body.get("means")), as_dict(new_body.get("means")))
        added[reading.value] = sorted(_events(new_body) - _events(old_body))
        removed[reading.value] = sorted(_events(old_body) - _events(new_body))
    changed = moved or any(as_list(v) for v in [*added.values(), *removed.values()])
    return {
        "registration": REGISTRATION,
        "frozen_as_of": frozen.get("as_of"),
        "new_as_of": new.get("as_of"),
        "status": MOVED if changed else STABLE,
        "moved": moved,
        "events_added": added,
        "events_removed": removed,
    }
