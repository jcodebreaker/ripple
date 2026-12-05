import json
import math
from pathlib import Path

from pydantic import BaseModel

type Json = bool | int | float | str | list[Json] | dict[str, Json] | None

RELATIVE_TOLERANCE = 1e-12
ABSOLUTE_FLOOR = 1e-15
MAX_REPORTED = 25


def as_json(value: object) -> Json:
    loaded: Json = json.loads(json.dumps(value))
    return loaded


def dump(model: BaseModel) -> Json:
    dumped: Json = model.model_dump(mode="json")
    return dumped


def _nested(values: list[Json]) -> bool:
    return any(isinstance(v, dict | list) for v in values)


def _render(value: Json, depth: int) -> str:
    pad = " " * depth
    if isinstance(value, dict) and value:
        items = [
            f"{pad} {json.dumps(k)}: {_render(v, depth + 1)}" for k, v in sorted(value.items())
        ]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(value, list) and _nested(value):
        items = [f"{pad} {_render(v, depth + 1)}" for v in value]
        return "[\n" + ",\n".join(items) + "\n" + pad + "]"
    return json.dumps(value, sort_keys=True)


def render(value: Json) -> str:
    return _render(value, 0) + "\n"


def _close(expected: float, actual: float) -> bool:
    if math.isnan(expected) or math.isnan(actual):
        return math.isnan(expected) and math.isnan(actual)
    scale = max(abs(expected), abs(actual))
    return abs(expected - actual) <= max(ABSOLUTE_FLOOR, RELATIVE_TOLERANCE * scale)


def _differ(expected: Json, actual: Json, path: str) -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        if expected.keys() != actual.keys():
            return [f"{path}: keys {sorted(expected)} != {sorted(actual)}"]
        return [p for k in expected for p in _differ(expected[k], actual[k], f"{path}/{k}")]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} != {len(actual)}"]
        pairs = zip(expected, actual, strict=True)
        return [p for i, (e, a) in enumerate(pairs) for p in _differ(e, a, f"{path}/{i}")]
    if type(expected) is float and type(actual) is float and _close(expected, actual):
        return []
    if type(expected) is type(actual) and expected == actual:
        return []
    return [f"{path}: expected {expected!r}, found {actual!r}"]


def differences(expected: Json, actual: Json) -> list[str]:
    return _differ(expected, actual, "")


def check_golden(path: Path, actual: Json, update: bool) -> list[str]:
    canonical: Json = json.loads(render(actual))
    if update:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(canonical), "utf-8")
        return []
    if not path.is_file():
        return [f"{path} is missing; record it with --update-goldens"]
    expected: Json = json.loads(path.read_text("utf-8"))
    found = differences(expected, canonical)
    if len(found) > MAX_REPORTED:
        found = [*found[:MAX_REPORTED], f"... and {len(found) - MAX_REPORTED} more"]
    return found
