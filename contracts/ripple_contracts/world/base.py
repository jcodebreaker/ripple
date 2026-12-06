import math
import re
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from itertools import pairwise
from typing import Annotated, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field

NAME_PATTERN = r"^[a-z0-9_.-]+$"
SHA256_PATTERN = r"^[0-9a-f]{64}$"
RATIONALE_MAX_CHARS = 240
FORBIDDEN_SYMBOLS = frozenset("%$€¥£{}")
URL = re.compile(r"://|\bwww\.", re.IGNORECASE)

Name = Annotated[str, Field(pattern=NAME_PATTERN)]
Sha256 = Annotated[str, Field(pattern=SHA256_PATTERN)]
Share = Annotated[float, Field(ge=0.0, le=1.0)]
Label = Annotated[str, Field(min_length=1, max_length=200)]
Number = Annotated[float, Field(allow_inf_nan=False)]


class WorldModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Ordered(Protocol):
    def __lt__(self, other: Self, /) -> bool: ...


def sorted_unique[T: Ordered](keys: Sequence[T]) -> bool:
    return all(a < b for a, b in pairwise(keys))


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def rationale_ok(text: str) -> bool:
    clean = not any(ch.isdigit() or ch in FORBIDDEN_SYMBOLS for ch in text)
    fits = 0 < len(text) <= RATIONALE_MAX_CHARS and text.isprintable()
    return fits and clean and URL.search(text) is None


def finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(v) for v in values)


AS_OF_EXEMPT = "created_at"


def _dates(node: object) -> Iterator[date]:
    if isinstance(node, datetime):
        yield node.date()
    elif isinstance(node, date):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _dates(value)
    elif isinstance(node, list | tuple):
        for value in node:
            yield from _dates(value)


def latest_date(model: BaseModel) -> date | None:
    data = model.model_dump(mode="python")
    data.pop(AS_OF_EXEMPT, None)
    return max(_dates(data), default=None)
