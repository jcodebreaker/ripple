import hashlib
import json
from collections.abc import Set

from pydantic import BaseModel


def canonical_json(model: BaseModel, exclude: Set[str] = frozenset()) -> str:
    data = model.model_dump(mode="json", exclude=set(exclude))
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_hash(model: BaseModel, exclude: Set[str]) -> str:
    return hashlib.sha256(canonical_json(model, exclude).encode("utf-8")).hexdigest()
