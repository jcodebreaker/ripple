import hashlib
import json
from collections.abc import Set

from pydantic import BaseModel

SPEC_HASH_EXCLUDED = (
    "spec_id",
    "spec_version",
    "run_id",
    "created_at",
    "input_hash",
    "shock.shock_id",
    "shock.question",
    "shock.title",
    "shock.category",
    "shock.assumptions.*.label",
    "shock.assumptions.*.options.*.label",
    "nodes.*.entity.name",
    "nodes.*.entity.short_name",
    "nodes.*.entity.role",
    "nodes.*.entity.aliases",
    "edges.*.derivation",
    "slots.*.label",
    "slots.*.voi",
    "slots.*.status",
    "slots.*.owner",
    "slots.*.policy.rows.*.rationale",
    "slots.*.policy.rows.*.precedent",
    "params.*.note",
    "events.*.name",
    "events.*.quote",
    "events.*.source_url",
    "players.*.name",
    "players.*.who",
    "players.*.sees",
    "players.*.actions.*.label",
    "players.*.actions.*.description",
    "grid.*.label",
)
SHOCK_ID_EXCLUDED = frozenset({"shock_id"})
SHORT_ID_LENGTH = 16


def canonical_text(data: object) -> str:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def canonical_json(model: BaseModel, exclude: Set[str] = frozenset()) -> str:
    return canonical_text(model.model_dump(mode="json", exclude=set(exclude)))


def content_hash(model: BaseModel, exclude: Set[str]) -> str:
    return hashlib.sha256(canonical_json(model, exclude).encode("utf-8")).hexdigest()


def _drop(node: object, path: tuple[str, ...]) -> None:
    head, rest = path[0], path[1:]
    if head == "*" and isinstance(node, list):
        for item in node:
            _drop(item, rest)
    elif isinstance(node, dict) and head in node:
        if rest:
            _drop(node[head], rest)
        else:
            del node[head]


def spec_input_hash(spec: BaseModel) -> str:
    data = spec.model_dump(mode="json")
    for path in SPEC_HASH_EXCLUDED:
        _drop(data, tuple(path.split(".")))
    return hashlib.sha256(canonical_text(data).encode("utf-8")).hexdigest()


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
