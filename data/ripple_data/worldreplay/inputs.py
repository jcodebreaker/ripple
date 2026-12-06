from dataclasses import dataclass
from datetime import date

from ripple_contracts.world import (
    AnalogueEvent,
    Catalogue,
    Channel,
    EventLibrary,
    VersionKind,
    VersionRef,
    WorldEvent,
    WorldTables,
    with_event_id,
)
from ripple_data.market.frames import FloatSeries
from ripple_data.world.moves import event_start
from ripple_data.world.panel import WorldPanel, WorldPrices, session_day, start_position
from ripple_data.world.tables import build_tables
from ripple_data.worldreplay.registration import REGION, SCOPE, VERSION_ID, Reading


class CachedPrices:
    def __init__(self, prices: WorldPrices) -> None:
        self._prices = prices
        self._found: dict[str, FloatSeries | None] = {}

    def closes(self, symbol: str) -> FloatSeries | None:
        if symbol not in self._found:
            self._found[symbol] = self._prices.closes(symbol)
        return self._found[symbol]


@dataclass(frozen=True)
class ReplayInputs:
    reading: Reading
    event: WorldEvent
    left_out: AnalogueEvent
    as_of: date
    catalogue: Catalogue
    library: EventLibrary
    tables: WorldTables
    exclude_event: str | None
    strictly_before: date | None


@dataclass(frozen=True)
class Skipped:
    event_id: str
    reading: Reading
    reason: str


def replay_event(event: AnalogueEvent, as_of: date) -> WorldEvent:
    version = VersionRef(
        version_id=VERSION_ID,
        kind=VersionKind.YOURS,
        name=event.name,
        sentence=f"Replay of {event.name} with its curated features.",
        features=dict(event.features),
    )
    world = WorldEvent(
        event_id="",
        event_type=event.event_type,
        actors=[],
        region=REGION,
        features=dict(event.features),
        question=f"Replay of {event.name}",
        title=event.name,
        scope_hint=SCOPE,
        versions=[version],
        as_of=as_of,
    )
    return with_event_id(world)


def missing_priors(tables: WorldTables) -> list[str]:
    found = {p.channel for p in tables.preferred_priors()}
    return sorted(c.value for c in Channel if c not in found)


def trading_day_before(panel: WorldPanel, event: AnalogueEvent) -> date | None:
    sessions = panel.us_sessions
    position = start_position(sessions, event.first_session) - 1
    return session_day(sessions, position) if position >= 0 else None


class InputBuilder:
    def __init__(
        self, prices: WorldPrices, catalogue: Catalogue, library: EventLibrary, as_of: date
    ) -> None:
        self.prices = CachedPrices(prices)
        self.catalogue = catalogue
        self.library = library
        self.as_of = as_of
        self.full = WorldPanel(self.prices, as_of)
        self._today: WorldTables | None = None

    def today(self) -> WorldTables:
        if self._today is None:
            self._today = build_tables(self.prices, self.catalogue, self.library, self.as_of)
        return self._today

    def build(self, event: AnalogueEvent, reading: Reading) -> ReplayInputs | Skipped:
        if event_start(self.full, event) is None:
            return Skipped(event.event_id, reading, "the event's window ends after the as-of")
        found = (
            self._strictly_before(event)
            if reading is Reading.STRICTLY_BEFORE
            else self._all_but_one(event)
        )
        if isinstance(found, Skipped):
            return found
        missing = missing_priors(found.tables)
        if missing:
            reason = f"the tables have no channel prior for {', '.join(missing)}"
            return Skipped(event.event_id, reading, reason)
        return found

    def _all_but_one(self, event: AnalogueEvent) -> ReplayInputs:
        return ReplayInputs(
            reading=Reading.ALL_BUT_ONE,
            event=replay_event(event, self.as_of),
            left_out=event,
            as_of=self.as_of,
            catalogue=self.catalogue,
            library=self.library,
            tables=self.today(),
            exclude_event=event.event_id,
            strictly_before=None,
        )

    def _strictly_before(self, event: AnalogueEvent) -> ReplayInputs | Skipped:
        reading = Reading.STRICTLY_BEFORE
        before = trading_day_before(self.full, event)
        if before is None:
            return Skipped(event.event_id, reading, "no market prices before the event")
        cut = WorldPanel(self.prices, before)
        kept = [
            other
            for other in self.library.events
            if other.event_id != event.event_id
            and other.first_session < event.first_session
            and event_start(cut, other) is not None
        ]
        if not kept:
            return Skipped(event.event_id, reading, "no earlier event has a complete window")
        library = EventLibrary(
            library_version=f"{self.library.library_version}.before.{event.event_id}",
            events=kept,
        )
        return ReplayInputs(
            reading=reading,
            event=replay_event(event, before),
            left_out=event,
            as_of=before,
            catalogue=self.catalogue,
            library=library,
            tables=build_tables(self.prices, self.catalogue, library, before),
            exclude_event=None,
            strictly_before=event.first_session,
        )
