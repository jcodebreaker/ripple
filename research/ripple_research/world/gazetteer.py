import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ripple_contracts.world import ACTOR, Catalogue, Region

REGION_PRIORITY: tuple[Region, ...] = (
    Region.TAIWAN_STRAIT,
    Region.KOREAN_PENINSULA,
    Region.SOUTH_CHINA_SEA,
    Region.GULF,
    Region.RED_SEA,
    Region.LEVANT,
    Region.BLACK_SEA,
    Region.EASTERN_EUROPE,
    Region.EAST_ASIA,
    Region.SOUTH_ASIA,
    Region.NORTH_AFRICA,
    Region.SUB_SAHARAN_AFRICA,
    Region.LATIN_AMERICA,
    Region.WESTERN_EUROPE,
    Region.NORTH_AMERICA,
    Region.GLOBAL,
)
LEGAL_SUFFIX = re.compile(
    r"(?:,?\s+(?:inc|corp|corporation|co|company|plc|ltd|limited|holdings|group|sa|nv|ag|se)\.?)+$"
)
MIN_NAME_CHARS = 4

type HitKind = Literal["actor", "region", "target"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Country(_Strict):
    name: str = Field(min_length=1)
    region: Region
    aliases: list[str]


class GazetteerFile(_Strict):
    countries: dict[str, Country]
    region_phrases: dict[Region, list[str]]
    case_sensitive: list[str]
    targets: dict[str, list[str]]


@dataclass(frozen=True)
class Hit:
    start: int
    kind: HitKind
    value: str


@dataclass(frozen=True)
class Places:
    actors: tuple[str, ...]
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class _Entry:
    phrase: str
    kind: HitKind
    value: str
    exact: bool


QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'"})


def fold(text: str) -> str:
    plain = plain_text(text)
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in plain)


def plain_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(QUOTES)


@cache
def gazetteer() -> GazetteerFile:
    raw = resources.files("ripple_research.world").joinpath("gazetteer.json").read_text("utf-8")
    data = GazetteerFile.model_validate_json(raw, strict=False)
    bad = sorted(code for code in data.countries if ACTOR.fullmatch(code) is None)
    if bad:
        raise ValueError(f"country codes must be ISO alpha-2: {bad}")
    return data


def countries() -> Mapping[str, Country]:
    return gazetteer().countries


def country_name(code: str) -> str:
    return countries()[code].name


def home_region(code: str) -> Region:
    return countries()[code].region


def _pattern(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w&]){re.escape(phrase)}(?![\w&])")


def _scan(text: str, entries: Iterable[_Entry]) -> list[Hit]:
    plain = plain_text(text)
    lowered = fold(text)
    shouting = not any(c.islower() for c in plain)
    taken = [False] * len(lowered)
    hits: list[Hit] = []
    ordered = sorted(entries, key=lambda e: (-len(e.phrase), e.phrase, e.kind, e.value))
    for entry in ordered:
        exact = entry.exact and not shouting
        haystack = plain if exact else lowered
        phrase = entry.phrase if exact else fold(entry.phrase)
        for match in _pattern(phrase).finditer(haystack):
            start, end = match.span()
            if any(taken[start:end]):
                continue
            taken[start:end] = [True] * (end - start)
            hits.append(Hit(start, entry.kind, entry.value))
    return sorted(hits, key=lambda h: (h.start, h.kind, h.value))


@cache
def _place_entries() -> tuple[_Entry, ...]:
    data = gazetteer()
    exact = set(data.case_sensitive)
    entries: list[_Entry] = []
    for code, country in data.countries.items():
        for phrase in (country.name, *country.aliases):
            is_exact = phrase in exact
            entries.append(_Entry(phrase if is_exact else fold(phrase), "actor", code, is_exact))
    for region, phrases in data.region_phrases.items():
        for phrase in phrases:
            is_exact = phrase in exact
            text = phrase if is_exact else fold(phrase)
            entries.append(_Entry(text, "region", region.value, is_exact))
    return tuple(entries)


def find_places(text: str) -> Places:
    hits = _scan(text, _place_entries())
    actors: list[str] = []
    regions: list[Region] = []
    for hit in hits:
        if hit.kind == "actor" and hit.value not in actors:
            actors.append(hit.value)
        elif hit.kind == "region" and Region(hit.value) not in regions:
            regions.append(Region(hit.value))
    return Places(tuple(actors), tuple(regions))


def pick_region(places: Places) -> Region | None:
    if places.regions:
        return places.regions[0]
    homes = {home_region(code) for code in places.actors}
    return next((r for r in REGION_PRIORITY if r in homes), None)


def plain_name(name: str) -> str:
    return LEGAL_SUFFIX.sub("", fold(name).strip())


def _target_entries(catalogue: Catalogue) -> list[_Entry]:
    by_symbol = {row.symbol: row.target_id for row in catalogue.rows}
    entries: list[_Entry] = []
    for symbol, phrases in gazetteer().targets.items():
        target_id = by_symbol.get(symbol)
        if target_id is not None:
            entries.extend(_Entry(fold(p), "target", target_id, False) for p in phrases)
    for row in catalogue.rows:
        name = plain_name(row.name)
        if len(name) >= MIN_NAME_CHARS:
            entries.append(_Entry(name, "target", row.target_id, False))
    return entries


def find_targets(text: str, catalogue: Catalogue) -> list[str]:
    hits = _scan(text, _target_entries(catalogue))
    return sorted({h.value for h in hits})


def actor_names(codes: Sequence[str]) -> list[str]:
    return [country_name(code) for code in codes]
