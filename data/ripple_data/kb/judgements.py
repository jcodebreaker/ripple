from ripple_contracts.errors import ValidationFailed
from ripple_contracts.judgement import JudgementSet, JudgePack, pack_hash
from ripple_data.errors import StorageConflictError
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text


def check_pack(judgement_set: JudgementSet, pack: JudgePack) -> None:
    if pack_hash(pack) != judgement_set.pack_hash:
        raise ValidationFailed(f"judgement set {judgement_set.key} was not made from this pack")


class JudgementSetStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def save_judgement_set(
        self, judgement_set: JudgementSet, pack: JudgePack, spec_hash: str
    ) -> None:
        check_pack(judgement_set, pack)
        key = judgement_set.key
        with self._db.transaction():
            kept = self._db.execute("SELECT 1 FROM judgement_set WHERE key = ?", (key,))
            if kept.fetchone() is None:
                self._db.execute(
                    "INSERT INTO judgement_set VALUES (?,?,?,?,?,?)",
                    (
                        key,
                        judgement_set.pack_hash,
                        judgement_set.manifest.model_dump_json(),
                        pack.model_dump_json(),
                        judgement_set.model_dump_json(),
                        dt_text(judgement_set.created_at),
                    ),
                )
            found = self._db.execute(
                "SELECT key FROM judgement_spec WHERE spec_hash = ?", (spec_hash,)
            ).fetchone()
            if found is None:
                self._db.execute("INSERT INTO judgement_spec VALUES (?,?)", (spec_hash, key))
            elif str(found[0]) != key:
                raise StorageConflictError(
                    f"spec {spec_hash} already has judgement set {found[0]}, not {key}"
                )

    def load_judgement_set(self, key: str) -> JudgementSet | None:
        row = self._db.execute("SELECT set_json FROM judgement_set WHERE key = ?", (key,))
        found = row.fetchone()
        return None if found is None else JudgementSet.model_validate_json(str(found[0]))

    def judgement_set_for_spec(self, spec_hash: str) -> JudgementSet | None:
        row = self._db.execute("SELECT key FROM judgement_spec WHERE spec_hash = ?", (spec_hash,))
        found = row.fetchone()
        return None if found is None else self.load_judgement_set(str(found[0]))

    def judgement_pack(self, key: str) -> JudgePack | None:
        row = self._db.execute("SELECT pack_json FROM judgement_set WHERE key = ?", (key,))
        found = row.fetchone()
        return None if found is None else JudgePack.model_validate_json(str(found[0]))
