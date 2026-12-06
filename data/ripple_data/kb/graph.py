import re
from datetime import date, datetime

from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Edge, Entity, Subgraph
from ripple_data.kb.db import Database
from ripple_data.kb.edge_versions import is_replaced_by, is_visible, same_content
from ripple_data.kb.rows import edge_from, entity_from, entity_values
from ripple_data.kb.timefmt import dt_text, opt_date_text, opt_dt_text

INSERT_EDGE = (
    "INSERT INTO edge (edge_id, src_id, dst_id, type, exposure_kind, exposure_basis, "
    "exposure_mean, exposure_n_eff, p_exists, sign_prior, lag_class, period, confidence, tier, "
    "review_status, inferred, derivation, valid_from, valid_to, recorded_at, superseded_at, "
    "pipeline_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)

ALL_VERSIONS = (
    "SELECT * FROM edge ORDER BY edge_version_id",
    "SELECT edge_version_id, claim_id FROM edge_evidence ORDER BY rowid",
)
ONE_EDGE = (
    "SELECT * FROM edge WHERE edge_id = ? ORDER BY edge_version_id",
    "SELECT edge_version_id, claim_id FROM edge_evidence WHERE edge_version_id IN "
    "(SELECT edge_version_id FROM edge WHERE edge_id = ?) ORDER BY rowid",
)


def _names(entity: Entity) -> list[str]:
    return [entity.entity_id, entity.name, entity.short_name, entity.ticker, *entity.aliases]


def _mentions(haystack: str, name: str) -> bool:
    pattern = r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)"
    return re.search(pattern, haystack) is not None


def _edge_values(edge: Edge) -> tuple[object, ...]:
    return (
        edge.edge_id,
        edge.src_id,
        edge.dst_id,
        str(edge.type),
        edge.exposure_kind.value,
        edge.exposure_basis.value,
        edge.exposure_mean,
        edge.exposure_n_eff,
        edge.p_exists,
        edge.sign_prior,
        edge.lag_class.value,
        edge.period,
        edge.confidence,
        edge.tier.value,
        edge.review_status.value,
        int(edge.inferred),
        edge.derivation,
        edge.valid_from.isoformat(),
        opt_date_text(edge.valid_to),
        dt_text(edge.recorded_at),
        opt_dt_text(edge.superseded_at),
        edge.pipeline_version,
    )


class GraphStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def put_entity(self, entity: Entity) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO entity VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            entity_values(entity),
        )

    def list_entities(self) -> list[Entity]:
        rows = self._db.execute("SELECT * FROM entity ORDER BY entity_id").fetchall()
        return [entity_from(r) for r in rows]

    def get_entity(self, entity_id: str) -> Entity:
        row = self._db.execute("SELECT * FROM entity WHERE entity_id = ?", (entity_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"unknown entity {entity_id}")
        return entity_from(row)

    def resolve_entity(self, text: str) -> list[Entity]:
        haystack = text.casefold()
        return [e for e in self.list_entities() if any(_mentions(haystack, n) for n in _names(e))]

    def neighbourhood(self, entity_id: str, hops: int, as_of: date | None) -> Subgraph:
        with self._db.snapshot():
            return self._neighbourhood(entity_id, hops, as_of)

    def _neighbourhood(self, entity_id: str, hops: int, as_of: date | None) -> Subgraph:
        self.get_entity(entity_id)
        visible = self.visible_edges(as_of)
        distance = {entity_id: 0}
        frontier = {entity_id}
        for hop in range(1, hops + 1):
            reached = {e.dst_id for e in visible if e.src_id in frontier} - distance.keys()
            distance.update(dict.fromkeys(sorted(reached), hop))
            frontier = reached
        edges = [e for e in visible if e.src_id in distance and e.dst_id in distance]
        entities = [self.get_entity(k) for k in sorted(distance)]
        return Subgraph(entities=entities, edges=edges, hops=dict(sorted(distance.items())))

    def edges_between(self, entity_ids: list[str], as_of: date | None) -> list[Edge]:
        wanted = set(entity_ids)
        return [e for e in self.visible_edges(as_of) if e.src_id in wanted and e.dst_id in wanted]

    def edge_history(self, edge_id: str) -> list[Edge]:
        return [e for _, e in self._all_versions(edge_id)]

    def visible_edges(self, as_of: date | None) -> list[Edge]:
        chosen = (e for _, e in self._all_versions() if is_visible(e, as_of))
        return sorted(chosen, key=lambda e: (e.edge_id, e.valid_from))

    def upsert_edge(self, edge: Edge) -> Edge:
        with self._db.transaction():
            self.get_entity(edge.src_id)
            self.get_entity(edge.dst_id)
            self._check_claims(edge.evidence_ids)
            versions = self._all_versions(edge.edge_id)
            for vid in (v for v, e in versions if is_replaced_by(e, edge)):
                self._db.execute(
                    "UPDATE edge SET superseded_at = ? WHERE edge_version_id = ?",
                    (dt_text(edge.recorded_at), vid),
                )
            self._insert_version(edge)
        return edge

    def latest_recorded_at(self, edge_id: str) -> datetime | None:
        versions = self._all_versions(edge_id)
        return max((e.recorded_at for _, e in versions), default=None)

    def stored_version(self, edge: Edge) -> Edge | None:
        for _, stored in self._all_versions(edge.edge_id):
            if (stored.valid_from, stored.recorded_at) == (edge.valid_from, edge.recorded_at):
                return stored
        return None

    def has_version(self, edge: Edge) -> bool:
        stored = self.stored_version(edge)
        return stored is not None and same_content(stored, edge)

    def _insert_version(self, edge: Edge) -> None:
        cursor = self._db.execute(INSERT_EDGE, _edge_values(edge))
        for claim_id in edge.evidence_ids:
            self._db.execute(
                "INSERT OR IGNORE INTO edge_evidence VALUES (?,?,?)",
                (cursor.lastrowid, claim_id, 1.0),
            )

    def _check_claims(self, claim_ids: list[str]) -> None:
        for claim_id in claim_ids:
            found = self._db.execute("SELECT 1 FROM claim WHERE claim_id = ?", (claim_id,))
            if found.fetchone() is None:
                raise NotFoundError(f"edge evidence {claim_id} is not a stored claim")

    def _all_versions(self, edge_id: str | None = None) -> list[tuple[int, Edge]]:
        queries, params = (ALL_VERSIONS, ()) if edge_id is None else (ONE_EDGE, (edge_id,))
        with self._db.snapshot():
            rows = self._db.execute(queries[0], params).fetchall()
            link_rows = self._db.execute(queries[1], params).fetchall()
        links: dict[int, list[str]] = {}
        for row in link_rows:
            links.setdefault(int(row[0]), []).append(str(row[1]))
        return [
            (int(r["edge_version_id"]), edge_from(r, links.get(int(r["edge_version_id"]), [])))
            for r in rows
        ]
