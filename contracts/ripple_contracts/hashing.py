import hashlib
import json
from collections.abc import Set

from pydantic import BaseModel

SPEC_HASH_EXCLUDED = frozenset({"spec_id", "run_id", "created_at", "input_hash"})
SHOCK_ID_EXCLUDED = frozenset({"shock_id"})
SHORT_ID_LENGTH = 16


def canonical_json(model: BaseModel, exclude: Set[str] = frozenset()) -> str:
    data = model.model_dump(mode="json", exclude=set(exclude))
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_hash(model: BaseModel, exclude: Set[str]) -> str:
    return hashlib.sha256(canonical_json(model, exclude).encode("utf-8")).hexdigest()


def spec_input_hash(spec: BaseModel) -> str:
    return content_hash(spec, SPEC_HASH_EXCLUDED)


def shock_content_id(shock: BaseModel) -> str:
    return f"shk_{content_hash(shock, SHOCK_ID_EXCLUDED)[:SHORT_ID_LENGTH]}"


def claim_id(
    doc_id: str,
    span: tuple[int, int],
    slot_id: str,
    quote: str,
    value_span: tuple[int, int] | None = None,
) -> str:
    quote_digest = hashlib.sha256(quote.encode("utf-8")).hexdigest()[:SHORT_ID_LENGTH]
    key = f"{doc_id}:{span[0]}:{span[1]}:{slot_id}:{quote_digest}"
    if value_span is not None:
        key = f"{key}:{value_span[0]}:{value_span[1]}"
    return f"clm_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:SHORT_ID_LENGTH]}"
