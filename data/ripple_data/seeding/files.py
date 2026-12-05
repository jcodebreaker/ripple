import csv
from datetime import date, datetime
from pathlib import Path

from pydantic import BaseModel

from ripple_contracts.enums import Calendar, RoleClass
from ripple_contracts.models import Document, Entity
from ripple_data.documents import doc_id_for, storage_path_for
from ripple_data.seeding.models import PriorTable, SeedEdge, SeedEvent, SeedSource

ENTITIES_FILE = "entities.csv"
EDGES_FILE = "edges.jsonl"
DOCUMENTS_FILE = "documents.jsonl"
EVENTS_FILE = "events.jsonl"
PRIORS_FILE = "priors.json"
EARNINGS_FILE = "earnings_days.csv"
FISCAL_FILE = "fiscal_year_ends.csv"
DOCS_DIR = "docs"


class SeedDocument(SeedSource):
    sha256: str | None = None
    fetched_at: datetime | None = None

    def document(self, docs_dir: Path) -> Document:
        if self.sha256 is None or self.fetched_at is None:
            raise ValueError(f"{self.url} has not been snapshotted")
        return Document(
            doc_id=doc_id_for(self.sha256),
            url=self.url,
            title=self.title,
            publisher=self.publisher,
            form_type=self.form_type,
            tier=self.tier,
            published_at=self.published_at,
            fetched_at=self.fetched_at,
            sha256=self.sha256,
            storage_path=str(storage_path_for(docs_dir, self.sha256)),
        )


def _optional(text: str) -> str | None:
    return text.strip() or None


def _entity(row: dict[str, str]) -> Entity:
    return Entity(
        entity_id=row["entity_id"],
        name=row["name"],
        short_name=row["short_name"],
        ticker=row["ticker"],
        yf_symbol=row["yf_symbol"],
        alt_yf_symbol=_optional(row["alt_yf_symbol"]),
        country=row["country"],
        calendar=Calendar(row["calendar"]),
        currency=row["currency"],
        role=row["role"],
        role_class=RoleClass(row["role_class"]),
        is_hub=row["is_hub"] == "1",
        founder_led=row["founder_led"] == "1",
        cik=_optional(row["cik"]),
        aliases=[a for a in row["aliases"].split("|") if a],
    )


def _jsonl[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    lines = path.read_text("utf-8").splitlines()
    return [model.model_validate_json(line) for line in lines if line.strip()]


class SeedFiles:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.docs_dir = root / DOCS_DIR

    def entities(self) -> list[Entity]:
        with (self.root / ENTITIES_FILE).open(encoding="utf-8", newline="") as handle:
            return [_entity(row) for row in csv.DictReader(handle)]

    def edges(self) -> list[SeedEdge]:
        return _jsonl(self.root / EDGES_FILE, SeedEdge)

    def documents(self) -> list[SeedDocument]:
        return _jsonl(self.root / DOCUMENTS_FILE, SeedDocument)

    def events(self) -> list[SeedEvent]:
        return _jsonl(self.root / EVENTS_FILE, SeedEvent)

    def priors(self) -> PriorTable:
        return PriorTable.model_validate_json((self.root / PRIORS_FILE).read_text("utf-8"))

    def earnings_days(self) -> dict[str, list[date]]:
        found: dict[str, list[date]] = {}
        with (self.root / EARNINGS_FILE).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                found.setdefault(row["hub_id"], []).append(date.fromisoformat(row["filed_at"]))
        return found

    def annual_reports(self) -> dict[str, tuple[str, date]]:
        with (self.root / FISCAL_FILE).open(encoding="utf-8", newline="") as handle:
            return {
                row["accession"]: (row["cik"], date.fromisoformat(row["period_of_report"]))
                for row in csv.DictReader(handle)
            }

    def text(self, sha256: str) -> str:
        return storage_path_for(self.docs_dir, sha256).read_text("utf-8")

    def write_documents(self, documents: list[SeedDocument]) -> None:
        lines = [d.model_dump_json(exclude_none=False) for d in documents]
        (self.root / DOCUMENTS_FILE).write_text("\n".join(lines) + "\n", "utf-8")


def quotes_by_url(edges: list[SeedEdge], events: list[SeedEvent]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for edge in edges:
        for claim in edge.claims:
            found.setdefault(claim.doc_url, []).append(claim.quote)
    for event in events:
        found.setdefault(event.source_url, []).append(event.quote)
    return found
