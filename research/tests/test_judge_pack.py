import hashlib
from datetime import UTC, date, datetime, timedelta

import pytest

from ripple_contracts.enums import PackMode, SourceTier, VerifierResult
from ripple_contracts.models import AcceptedFiling, Document, Evidence, MarketState
from ripple_research.judge.pack import (
    hub_day_input,
    hub_day_window,
    hypothetical_input,
    link_evidence,
)
from ripple_research.judge.tickets import Ticket
from ripple_testing import InMemoryKB, make_spec
from ripple_testing.judging import HUB_CIK, PARAGRAPH, AllFilings
from ripple_testing.research import research_kb_data

SIGN_RULES = {k.id: k.sign for k in make_spec().registry.link_kinds}


class NoPrices(InMemoryKB):
    def market_state(self, entity_ids: list[str]) -> list[MarketState]:
        raise AssertionError("the pack builder read prices")

    def theme_vol_daily(self) -> float:
        raise AssertionError("the pack builder read prices")


def ticket(day: date) -> Ticket:
    return Ticket(hub="nvda", date=day, direction="down", earnings=False, score_bucket="top")


async def test_pack_builders_never_read_prices() -> None:
    kb = NoPrices(research_kb_data())
    spec = make_spec()
    assert hypothetical_input(spec, kb).pack.mode is PackMode.HYPOTHETICAL
    day = date(2026, 9, 9)
    _, end = hub_day_window(day)
    filings = AllFilings([end - timedelta(hours=1)])
    found = await hub_day_input(ticket(day), kb, filings, SIGN_RULES, 1)
    assert found.pack.mode is PackMode.HUB_DAY
    assert found.informed


@pytest.mark.parametrize(
    ("day", "start", "end"),
    [
        (
            date(2026, 3, 9),
            datetime(2026, 3, 6, 21, tzinfo=UTC),
            datetime(2026, 3, 9, 20, tzinfo=UTC),
        ),
        (
            date(2026, 11, 2),
            datetime(2026, 10, 30, 20, tzinfo=UTC),
            datetime(2026, 11, 2, 21, tzinfo=UTC),
        ),
        (
            date(2026, 7, 6),
            datetime(2026, 7, 2, 20, tzinfo=UTC),
            datetime(2026, 7, 6, 20, tzinfo=UTC),
        ),
        (
            date(2026, 12, 8),
            datetime(2026, 12, 7, 21, tzinfo=UTC),
            datetime(2026, 12, 8, 21, tzinfo=UTC),
        ),
        (
            date(2026, 11, 27),
            datetime(2026, 11, 25, 21, tzinfo=UTC),
            datetime(2026, 11, 27, 18, tzinfo=UTC),
        ),
        (
            date(2026, 11, 30),
            datetime(2026, 11, 27, 18, tzinfo=UTC),
            datetime(2026, 11, 30, 21, tzinfo=UTC),
        ),
    ],
    ids=["dst-starts", "dst-ends", "after-a-holiday", "winter", "half-day", "after-a-half-day"],
)
async def test_hub_day_window_runs_close_to_close_in_new_york(
    day: date, start: datetime, end: datetime
) -> None:
    assert hub_day_window(day) == (start, end)
    minute = timedelta(minutes=1)
    moments = [start, start + minute, end, end + minute]
    filings = AllFilings(moments)
    found = await hub_day_input(ticket(day), InMemoryKB(research_kb_data()), filings, SIGN_RULES, 1)
    cited = {p.text.rsplit("Filed as ", 1)[-1].rstrip(".") for p in found.pack.passages if p.doc_id}
    assert cited == {filings.url(start + minute), filings.url(end)}


async def test_a_day_without_filings_is_uninformed() -> None:
    found = await hub_day_input(
        ticket(date(2026, 9, 9)), InMemoryKB(research_kb_data()), AllFilings([]), SIGN_RULES, 1
    )
    assert not found.informed
    assert [p.passage_id for p in found.pack.passages] == ["sp1", "sp2"]


class Shelf:
    def __init__(self, items: list[Evidence]) -> None:
        self.items = {e.evidence_id: e for e in items}

    def evidence(self, evidence_ids: list[str]) -> list[Evidence]:
        return [self.items[i] for i in evidence_ids if i in self.items]


def shelved(base: Evidence, name: str, published: date | None, score: float, ok: bool) -> Evidence:
    result = VerifierResult.EXACT if ok else VerifierResult.FAILED
    return base.model_copy(
        update={
            "evidence_id": name,
            "score": score,
            "claim": base.claim.model_copy(update={"verifier_result": result}),
            "document": base.document.model_copy(update={"published_at": published}),
        }
    )


@pytest.mark.parametrize(
    ("strict", "kept"),
    [(True, ["best", "early", "middle"]), (False, ["on_day", "undated", "best"])],
    ids=["hub-day", "same-day-question"],
)
def test_link_evidence_keeps_only_verified_dated_quotes_from_before_the_day(
    strict: bool, kept: list[str]
) -> None:
    base = research_kb_data().evidence[0]
    day = date(2026, 3, 10)
    items = [
        shelved(base, "best", date(2026, 3, 9), 0.9, True),
        shelved(base, "early", date(2026, 1, 5), 0.7, True),
        shelved(base, "middle", date(2026, 2, 5), 0.5, True),
        shelved(base, "low", date(2026, 2, 6), 0.3, True),
        shelved(base, "on_day", day, 0.99, True),
        shelved(base, "after", date(2026, 3, 11), 0.99, True),
        shelved(base, "undated", None, 0.95, True),
        shelved(base, "unverified", date(2026, 3, 1), 0.99, False),
    ]
    found = link_evidence(Shelf(items), [e.evidence_id for e in items], day, strict)
    assert [e.evidence_id for e in found] == kept


def test_a_backdated_question_uses_the_strict_evidence_rule() -> None:
    spec = make_spec()
    as_of = spec.shock.as_of
    data = research_kb_data()
    moved = [
        e.model_copy(update={"document": e.document.model_copy(update={"published_at": as_of})})
        if e.evidence_id == "clm_f1eb577fb7c4eaf6"
        else e
        for e in data.evidence
    ]
    kb = InMemoryKB(data.model_copy(update={"evidence": moved}))

    def cited(run_day: date) -> set[str]:
        pack = hypothetical_input(spec, kb, run_day).pack
        return {x.evidence_id for e in pack.edges for x in e.evidence}

    assert "clm_f1eb577fb7c4eaf6" in cited(as_of)
    assert cited(as_of + timedelta(days=30)) == cited(as_of) - {"clm_f1eb577fb7c4eaf6"}


class MixedFilings:
    def __init__(self, end: datetime) -> None:
        self.hits = [
            ("https://filings.example.test/peer", "0000002488", end - timedelta(hours=3)),
            ("https://filings.example.test/hub", HUB_CIK, end - timedelta(hours=1)),
        ]

    async def filings_between(
        self, ciks: list[str], start: datetime, end: datetime, forms: list[str]
    ) -> list[AcceptedFiling]:
        return [
            AcceptedFiling(
                url=url,
                title="Current report",
                form_type="8-K",
                cik=cik,
                filed_at=moment.date(),
                snippet="",
                accepted_at=moment,
            )
            for url, cik, moment in self.hits
        ]

    async def fetch(self, url: str) -> tuple[Document, str]:
        table = "Revenue 2026 2025 | 1,234 5,678 | 9,012 3,456 | 7,890 1,234 | 5,678 9,012"
        text = f"{table}\n\n{PARAGRAPH} Filed as {url}."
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


async def test_hub_filings_come_first_and_tables_are_dropped() -> None:
    day = date(2026, 9, 9)
    _, end = hub_day_window(day)
    found = await hub_day_input(
        ticket(day), InMemoryKB(research_kb_data()), MixedFilings(end), SIGN_RULES, 1
    )
    filed = [p.text for p in found.pack.passages if p.doc_id is not None]
    assert [t.rsplit("/", 1)[-1] for t in filed] == ["hub.", "peer."]
    assert all("Revenue" not in t for t in filed)
