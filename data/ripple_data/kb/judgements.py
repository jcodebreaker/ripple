from ripple_contracts.judgement import JudgementSet, JudgePack
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text


class JudgementSetStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def save_judgement_set(
        self, judgement_set: JudgementSet, pack: JudgePack, spec_hash: str
    ) -> None:
        with self._db.transaction():
            self._db.execute(
                "INSERT OR IGNORE INTO judgement_set VALUES (?,?,?,?,?,?)",
                (
                    judgement_set.key,
                    judgement_set.pack_hash,
                    judgement_set.manifest.model_dump_json(),
                    pack.model_dump_json(),
                    judgement_set.model_dump_json(),
                    dt_text(judgement_set.created_at),
                ),
            )
            self._db.execute(
                "INSERT OR IGNORE INTO judgement_spec VALUES (?,?)",
                (spec_hash, judgement_set.key),
            )

    def load_judgement_set(self, key: str) -> JudgementSet | None:
        row = self._db.execute("SELECT set_json FROM judgement_set WHERE key = ?", (key,))
        found = row.fetchone()
        return None if found is None else JudgementSet.model_validate_json(str(found[0]))

    def judgement_set_for_spec(self, spec_hash: str) -> JudgementSet | None:
        row = self._db.execute("SELECT key FROM judgement_spec WHERE spec_hash = ?", (spec_hash,))
        found = row.fetchone()
        return None if found is None else self.load_judgement_set(str(found[0]))
