import asyncio
import re
from collections.abc import Awaitable, Callable

from ripple_contracts.evidence import normalise
from ripple_contracts.models import FilingHit

type Search = Callable[[], Awaitable[list[FilingHit]]]
WHITESPACE = re.compile(r"\s+")


def normalise_query(query: str) -> str:
    terms = WHITESPACE.split(normalise(query).strip())
    return " ".join(sorted(t for t in terms if t))


def query_key(query: str, forms: list[str], company: str) -> str:
    form_key = ",".join(sorted({f.strip().upper() for f in forms if f.strip()}))
    return f"{normalise_query(query)}|{form_key}|{normalise_query(company)}"


class QueryLedger:
    def __init__(self) -> None:
        self._results: dict[str, list[FilingHit]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def search(self, key: str, run: Search) -> tuple[list[FilingHit], bool]:
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key in self._results:
                return self._results[key], True
            found = await run()
            self._results[key] = found
            return found, False
