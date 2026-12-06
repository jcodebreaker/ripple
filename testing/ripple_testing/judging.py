import hashlib
from datetime import UTC, datetime

from ripple_contracts.dists import Normal, NormalParams
from ripple_contracts.enums import DistKind, SlotKind, SlotStatus, SourceTier
from ripple_contracts.judgement import JudgementSet
from ripple_contracts.models import (
    JUDGED_PIPELINE_VERSION,
    AcceptedFiling,
    Document,
    ScenarioSpec,
    Slot,
)
from ripple_contracts.refs import THEME_GAIN

HUB_CIK = "0001045810"
PARAGRAPH = "Nvidia announced that its chief executive will leave the company at once."


class FakeApplier:
    def __init__(self) -> None:
        self.applied: list[tuple[ScenarioSpec, JudgementSet]] = []

    def apply_judgements(self, spec: ScenarioSpec, judgement_set: JudgementSet) -> ScenarioSpec:
        self.applied.append((spec, judgement_set))
        sector = judgement_set.sector
        mean = sector.effect.mean if sector is not None else 1.0
        sigma = sector.effect.sigma if sector is not None else 0.0
        slot = Slot(
            slot_id=str(THEME_GAIN),
            kind=SlotKind.THEME_GAIN,
            subject_id=spec.shock.target_id,
            label="sector reading",
            dist=Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mean, sigma=sigma)),
            confidence=0.5,
            n_eff=1.0,
            status=SlotStatus.FILLED,
        )
        slots = [s for s in spec.slots if s.slot_id != slot.slot_id] + [slot]
        return spec.model_copy(update={"slots": slots, "pipeline_version": JUDGED_PIPELINE_VERSION})


class AllFilings:
    def __init__(self, accepted: list[datetime]) -> None:
        self.accepted = accepted

    def url(self, moment: datetime) -> str:
        return f"https://filings.example.test/{moment.isoformat()}"

    async def filings_between(
        self, ciks: list[str], start: datetime, end: datetime, forms: list[str]
    ) -> list[AcceptedFiling]:
        return [
            AcceptedFiling(
                url=self.url(moment),
                title="Current report",
                form_type="8-K",
                cik=HUB_CIK,
                filed_at=moment.date(),
                snippet="",
                accepted_at=moment,
            )
            for moment in self.accepted
        ]

    async def fetch(self, url: str) -> tuple[Document, str]:
        text = f"{PARAGRAPH} Filed as {url}."
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        document = Document(
            doc_id="doc_" + digest[:16],
            url=url,
            title="Current report",
            publisher="Fake filings",
            form_type="8-K",
            tier=SourceTier.FILING,
            published_at=None,
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
            sha256=digest,
            storage_path="",
        )
        return document, text
