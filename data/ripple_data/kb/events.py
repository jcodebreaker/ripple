import json
from collections.abc import Callable

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import EventReaction, EventRecord
from ripple_data.kb.db import Database
from ripple_data.kb.rows import event_from, reaction_from

type ReactionFn = Callable[[EventRecord], list[EventReaction]]


class EventStore:
    def __init__(self, database: Database, reactions: ReactionFn | None) -> None:
        self._db = database
        self.reactions = reactions

    def events(self, shock_class: ShockClass) -> list[EventRecord]:
        with self._db.snapshot():
            rows = self._db.execute(
                "SELECT * FROM event WHERE shock_class = ? ORDER BY event_date, event_id",
                (shock_class.value,),
            ).fetchall()
            return [event_from(r, self._reactions_of(str(r["event_id"]))) for r in rows]

    def add_event(self, event: EventRecord) -> EventRecord:
        stored = event
        if not event.reactions and self.reactions is not None:
            stored = event.model_copy(update={"reactions": self.reactions(event)})
        with self._db.transaction():
            self._db.execute("DELETE FROM event_reaction WHERE event_id = ?", (stored.event_id,))
            self._db.execute(
                "INSERT OR REPLACE INTO event VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    stored.event_id,
                    stored.shock_class.value,
                    stored.entity_id,
                    stored.yf_symbol,
                    stored.name,
                    stored.event_date.isoformat(),
                    json.dumps(stored.features, sort_keys=True),
                    stored.magnitude,
                    stored.source_url,
                    stored.quote,
                ),
            )
            self._db.executemany(
                "INSERT INTO event_reaction VALUES (?,?,?,?,?,?)",
                [
                    (stored.event_id, r.window.value, r.series.value, r.car_pct, r.z, r.sigma_daily)
                    for r in stored.reactions
                ],
            )
        return stored

    def _reactions_of(self, event_id: str) -> list[EventReaction]:
        rows = self._db.execute(
            "SELECT * FROM event_reaction WHERE event_id = ? ORDER BY rowid", (event_id,)
        ).fetchall()
        return [reaction_from(r) for r in rows]
