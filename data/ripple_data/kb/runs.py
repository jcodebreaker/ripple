from typing import NamedTuple

from pydantic import ValidationError

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_data.errors import StaleSpecError
from ripple_data.kb.db import Database
from ripple_data.kb.timefmt import dt_text


class Queries(NamedTuple):
    latest: str
    exact: str


STALE_SPEC = "This run was saved by an older version; ask it again."
SPEC_QUERIES = Queries(
    "SELECT spec_json FROM spec_version WHERE run_id = ? ORDER BY spec_version DESC LIMIT 1",
    "SELECT spec_json FROM spec_version WHERE run_id = ? AND spec_version = ?",
)
SNAPSHOT_QUERIES = Queries(
    "SELECT snapshot_json FROM snapshot WHERE run_id = ? ORDER BY version DESC LIMIT 1",
    "SELECT snapshot_json FROM snapshot WHERE run_id = ? AND version = ?",
)


class RunArtifactStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def save_spec(self, spec: ScenarioSpec) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO spec_version VALUES (?,?,?,?,?)",
            (
                spec.run_id,
                spec.spec_version,
                spec.input_hash,
                spec.model_dump_json(),
                dt_text(spec.created_at),
            ),
        )

    def load_spec(self, run_id: str, spec_version: int | None) -> ScenarioSpec:
        stored = self._pick(SPEC_QUERIES, run_id, spec_version)
        try:
            return ScenarioSpec.model_validate_json(stored)
        except ValidationError as error:
            raise StaleSpecError(STALE_SPEC) from error

    def save_snapshot(self, snapshot: Snapshot) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO snapshot VALUES (?,?,?,?,?)",
            (
                snapshot.run_id,
                snapshot.version,
                snapshot.stage.value,
                snapshot.model_dump_json(),
                dt_text(snapshot.created_at),
            ),
        )

    def load_snapshot(self, run_id: str, version: int | None) -> Snapshot:
        return Snapshot.model_validate_json(self._pick(SNAPSHOT_QUERIES, run_id, version))

    def _pick(self, queries: Queries, run_id: str, version: int | None) -> str:
        if version is None:
            row = self._db.execute(queries.latest, (run_id,)).fetchone()
            if row is None:
                raise NotFoundError(f"no stored versions for run {run_id}")
            return str(row[0])
        row = self._db.execute(queries.exact, (run_id, version)).fetchone()
        if row is None:
            raise NotFoundError(f"run {run_id} has no version {version}")
        return str(row[0])
