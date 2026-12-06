import json
from pathlib import Path

from pydantic import BaseModel

from ripple_contracts.enums import AgentState, ShockClass
from ripple_contracts.models import Document, FilingHit, FilingMeta
from ripple_contracts.protocols import FilingSource
from ripple_research.backends.base import CallRequest, CallResult, LLMBackend, ProgressSink
from ripple_research.backends.fixtures import (
    MANIFEST,
    FixtureCall,
    FixtureDocument,
    FixtureStep,
    Manifest,
    load_manifest,
)
from ripple_research.clock import Clock

MS_PER_S = 1000.0
RECORDED_WITH = "live recording"


def merged(kept: Manifest, new: Manifest) -> Manifest:
    calls = {c.key: c for c in kept.calls} | {c.key: c for c in new.calls}
    documents = {d.url: d for d in kept.documents} | {d.url: d for d in new.documents}
    questions = list(dict.fromkeys([*kept.example_questions, *new.example_questions]))
    return new.model_copy(
        update={
            "calls": list(calls.values()),
            "documents": list(documents.values()),
            "example_questions": questions,
        }
    )


class FixtureRecorder:
    def __init__(self) -> None:
        self.calls: list[FixtureCall] = []
        self.documents: dict[str, tuple[FixtureDocument, str]] = {}
        self.meta: dict[str, FilingMeta] = {}

    def add_document(self, document: Document, text: str) -> None:
        meta = FixtureDocument(
            url=document.url,
            sha256=document.sha256,
            title=document.title,
            publisher=document.publisher,
            form_type=document.form_type,
            tier=document.tier,
            published_at=document.published_at,
        )
        self.documents[document.url] = (meta, text)

    def manifest(self, shock_class: ShockClass, target_id: str, question: str) -> Manifest:
        return Manifest(
            scenario_id=f"{target_id}_{shock_class}",
            shock_class=shock_class,
            target_id=target_id,
            example_questions=[question],
            recorded_with=RECORDED_WITH,
            calls=list(self.calls),
            documents=[
                meta.model_copy(update={"meta": self.meta.get(url)})
                for url, (meta, _) in self.documents.items()
            ],
        )

    def write(
        self,
        root: Path,
        shock_class: ShockClass,
        target_id: str,
        question: str,
        merge: bool = False,
    ) -> Path:
        manifest = self.manifest(shock_class, target_id, question)
        directory = root / manifest.scenario_id
        if merge and (directory / MANIFEST).is_file():
            manifest = merged(load_manifest(directory), manifest)
        (directory / "docs").mkdir(parents=True, exist_ok=True)
        for meta, text in self.documents.values():
            path = directory / "docs" / f"{meta.sha256}.txt"
            with path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        payload = manifest.model_dump(mode="json")
        (directory / MANIFEST).write_text(json.dumps(payload, indent=2) + "\n", "utf-8")
        return directory


class RecordingBackend:
    def __init__(self, inner: LLMBackend, recorder: FixtureRecorder, clock: Clock) -> None:
        self._inner = inner
        self._recorder = recorder
        self._clock = clock

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        started = self._clock.monotonic()
        steps: list[FixtureStep] = []

        async def capture(state: AgentState, detail: str) -> None:
            elapsed = round((self._clock.monotonic() - started) * MS_PER_S)
            delay = max(0, elapsed - sum(s.delay_ms for s in steps))
            steps.append(FixtureStep(delay_ms=delay, state=state, detail=detail))
            await progress(state, detail)

        result = await self._inner.call(request, capture)
        self._recorder.calls.append(
            FixtureCall(
                key=request.key,
                role=request.role,
                model=result.served_model or result.model,
                delay_ms=round((self._clock.monotonic() - started) * MS_PER_S),
                steps=steps,
                output=result.output.model_dump(mode="json"),
            )
        )
        return result

    async def aclose(self) -> None:
        await self._inner.aclose()


class RecordingFilingSource:
    def __init__(self, inner: FilingSource, recorder: FixtureRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def search(
        self, query: str, forms: list[str], ciks: list[str], limit: int
    ) -> list[FilingHit]:
        return await self._inner.search(query, forms, ciks, limit)

    async def fetch(self, url: str) -> tuple[Document, str]:
        document, text = await self._inner.fetch(url)
        self._recorder.add_document(document, text)
        return document, text

    async def filing_meta(self, url: str) -> FilingMeta | None:
        meta = await self._inner.filing_meta(url)
        if meta is not None:
            self._recorder.meta[url] = meta
        return meta
