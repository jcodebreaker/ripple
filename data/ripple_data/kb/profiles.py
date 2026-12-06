import sqlite3
from datetime import datetime

from ripple_contracts.errors import NotFoundError
from ripple_contracts.profile import (
    ProfileFact,
    ProfileStatus,
    ReviewItem,
    fact_replaced_by,
    fact_visible,
)
from ripple_data.kb.changes import ChangeLog
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text, opt_date_text, opt_dt_parse, opt_dt_text

INSERT_FACT = (
    "INSERT INTO profile_fact (fact_id, entity_id, kind, fact_json, valid_from, valid_to, "
    "recorded_at, superseded_at) VALUES (?,?,?,?,?,?,?,?)"
)
STORED_EXCLUDED = frozenset({"superseded_at"})


def _fact_from(row: sqlite3.Row) -> ProfileFact:
    fact = ProfileFact.model_validate_json(str(row["fact_json"]))
    return fact.model_copy(update={"superseded_at": opt_dt_parse(row["superseded_at"])})


class ProfileFactStore(ChangeLog):
    def __init__(self, database: Database) -> None:
        super().__init__(database)
        self._db = database

    def upsert_fact(self, fact: ProfileFact) -> ProfileFact:
        with self._db.write_lock, self._db.transaction():
            self._check_claims(fact.evidence_ids)
            for vid, stored in self._versions(fact.fact_id):
                if fact_replaced_by(stored, fact):
                    self._db.execute(
                        "UPDATE profile_fact SET superseded_at = ? WHERE fact_version_id = ?",
                        (dt_text(fact.recorded_at), vid),
                    )
            cursor = self._db.execute(INSERT_FACT, self._values(fact))
            for claim_id in fact.evidence_ids:
                self._db.execute(
                    "INSERT OR IGNORE INTO profile_fact_evidence VALUES (?,?)",
                    (cursor.lastrowid, claim_id),
                )
        return fact

    def facts(self, entity_id: str | None, at: datetime | None = None) -> list[ProfileFact]:
        if entity_id is None:
            rows = self._db.execute("SELECT * FROM profile_fact ORDER BY fact_version_id")
        else:
            rows = self._db.execute(
                "SELECT * FROM profile_fact WHERE entity_id = ? ORDER BY fact_version_id",
                (entity_id,),
            )
        found = [f for f in map(_fact_from, rows.fetchall()) if fact_visible(f, at)]
        return sorted(found, key=lambda f: (f.kind.value, f.key, f.object_key, f.valid_from))

    def fact_history(self, fact_id: str) -> list[ProfileFact]:
        return [f for _, f in self._versions(fact_id)]

    def status(self, entity_id: str) -> ProfileStatus | None:
        row = self._db.execute(
            "SELECT status_json FROM profile_status WHERE entity_id = ?", (entity_id,)
        ).fetchone()
        return None if row is None else ProfileStatus.model_validate_json(str(row[0]))

    def set_status(self, status: ProfileStatus) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO profile_status VALUES (?,?)",
            (status.entity_id, status.model_dump_json()),
        )

    def mark_filing_seen(self, entity_id: str, accession: str, at: datetime) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO filing_seen VALUES (?,?,?)", (entity_id, accession, dt_text(at))
        )

    def seen_filings(self, entity_id: str) -> set[str]:
        rows = self._db.execute(
            "SELECT accession FROM filing_seen WHERE entity_id = ?", (entity_id,)
        ).fetchall()
        return {str(r[0]) for r in rows}

    def add_review(self, item: ReviewItem) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO review_queue VALUES (?,?,?)",
            (item.item_id, item.model_dump_json(), dt_text(item.created_at)),
        )

    def reviews(self) -> list[ReviewItem]:
        rows = self._db.execute("SELECT item_json FROM review_queue ORDER BY created_at, item_id")
        return [ReviewItem.model_validate_json(str(r[0])) for r in rows.fetchall()]

    def _versions(self, fact_id: str) -> list[tuple[int, ProfileFact]]:
        rows = self._db.execute(
            "SELECT * FROM profile_fact WHERE fact_id = ? ORDER BY fact_version_id", (fact_id,)
        ).fetchall()
        return [(int(r["fact_version_id"]), _fact_from(r)) for r in rows]

    def _values(self, fact: ProfileFact) -> tuple[object, ...]:
        return (
            fact.fact_id,
            fact.entity_id,
            fact.kind.value,
            fact.model_dump_json(exclude=set(STORED_EXCLUDED)),
            fact.valid_from.isoformat(),
            opt_date_text(fact.valid_to),
            dt_text(fact.recorded_at),
            opt_dt_text(fact.superseded_at),
        )

    def _check_claims(self, claim_ids: list[str]) -> None:
        for claim_id in claim_ids:
            found = self._db.execute("SELECT 1 FROM claim WHERE claim_id = ?", (claim_id,))
            if found.fetchone() is None:
                raise NotFoundError(f"profile evidence {claim_id} is not a stored claim")
