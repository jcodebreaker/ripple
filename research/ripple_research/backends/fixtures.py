import hashlib
from datetime import date
from importlib import resources
from pathlib import Path

from pydantic import Field, JsonValue, ValidationError

from ripple_contracts.enums import AgentRole, AgentState, ShockClass, SourceTier
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Document, FilingHit, FilingMeta, Model
from ripple_research.clock import Clock
from ripple_research.errors import FixtureInvalidError

MANIFEST = "manifest.json"
SNIPPET_CHARS = 200


class FixtureStep(Model):
    delay_ms: int = 0
    state: AgentState
    detail: str


class FixtureCall(Model):
    key: str
    role: AgentRole
    model: str
    delay_ms: int = 0
    steps: list[FixtureStep] = Field(default_factory=list)
    output: dict[str, JsonValue]


class FixtureDocument(Model):
    url: str
    sha256: str
    title: str
    publisher: str
    form_type: str | None = None
    tier: SourceTier
    published_at: date | None = None
    meta: FilingMeta | None = None


class Manifest(Model):
    scenario_id: str
    shock_class: ShockClass
    target_id: str
    example_questions: list[str]
    recorded_with: str
    calls: list[FixtureCall]
    documents: list[FixtureDocument]


class Recording(Model):
    recorded_with: str
    calls: list[FixtureCall]


def load_recording(path: Path) -> Recording:
    try:
        return Recording.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValidationError) as error:
        raise FixtureInvalidError(f"cannot load recording {path.name}: {error}") from error


def default_fixture_root() -> Path:
    return Path(str(resources.files("ripple_research"))).parent / "fixtures"


def load_manifest(directory: Path) -> Manifest:
    try:
        return Manifest.model_validate_json((directory / MANIFEST).read_text("utf-8"))
    except (OSError, ValidationError) as error:
        raise FixtureInvalidError(
            f"cannot load fixture manifest in {directory.name}: {error}"
        ) from error


def find_scenario(root: Path, shock_class: str, target_id: str) -> Path | None:
    if not root.is_dir():
        return None
    for directory in sorted(p for p in root.iterdir() if (p / MANIFEST).is_file()):
        manifest = load_manifest(directory)
        if manifest.shock_class == shock_class and manifest.target_id == target_id:
            return directory
    return None


def _read_exact(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


class FixtureFilingSource:
    def __init__(self, directory: Path, manifest: Manifest, clock: Clock) -> None:
        self._directory = directory
        self._documents = {d.url: d for d in manifest.documents}
        self._clock = clock

    def _text(self, meta: FixtureDocument) -> str:
        path = self._directory / "docs" / f"{meta.sha256}.txt"
        text = _read_exact(path)
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != meta.sha256:
            raise FixtureInvalidError(f"fixture document {path.name} does not match its hash")
        return text

    async def fetch(self, url: str) -> tuple[Document, str]:
        meta = self._documents.get(url)
        if meta is None:
            raise NotFoundError(f"no fixture document for {url}")
        text = self._text(meta)
        document = Document(
            doc_id="doc_" + meta.sha256[:16],
            url=meta.url,
            title=meta.title,
            publisher=meta.publisher,
            form_type=meta.form_type,
            tier=meta.tier,
            published_at=meta.published_at,
            fetched_at=self._clock.now(),
            sha256=meta.sha256,
            storage_path=str(self._directory / "docs" / f"{meta.sha256}.txt"),
        )
        return document, text

    async def filing_meta(self, url: str) -> FilingMeta | None:
        found = self._documents.get(url)
        return found.meta if found else None

    async def search(
        self, query: str, forms: list[str], ciks: list[str], limit: int
    ) -> list[FilingHit]:
        terms = [t for t in query.casefold().split() if t]
        hits = []
        for url in sorted(self._documents):
            meta = self._documents[url]
            text = self._text(meta)
            folded = text.casefold()
            if not terms or not all(t in folded for t in terms):
                continue
            start = max(0, folded.index(terms[0]) - SNIPPET_CHARS // 2)
            hits.append(
                FilingHit(
                    url=url,
                    title=meta.title,
                    form_type=meta.form_type or "",
                    cik=ciks[0] if ciks else "",
                    filed_at=meta.published_at or self._clock.now().date(),
                    snippet=text[start : start + SNIPPET_CHARS],
                )
            )
        return hits[:limit]
