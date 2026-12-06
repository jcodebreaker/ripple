from datetime import date
from pathlib import Path

import pytest

from ripple_contracts.search import MAX_QUERY_WORDS, SearchHit, SearchRequest, SearchResponse
from ripple_research.bakeoff.harness import BakeoffReport, run_bakeoff
from ripple_research.bakeoff.questions import (
    GROUP_SIZE,
    build_questions,
    group_of,
    load_questions,
    save_questions,
)
from ripple_research.bakeoff.report import write_report
from ripple_testing.fake_search import FakeSearchProvider
from ripple_testing.research import FakeClock, research_kb

HITS = [
    SearchHit(url="https://www.sec.gov/Archives/a.htm", published_at=date(2026, 1, 5)),
    SearchHit(url="https://news.example.com/b", published_at=date(2026, 1, 5)),
    SearchHit(url="https://www.sec.gov/Archives/late.htm", published_at=date(2027, 1, 1)),
    SearchHit(url="https://investors.arista.com/undated"),
]


class TimedProvider(FakeSearchProvider):
    def __init__(self, clock: FakeClock, delays: list[float], name: str, fail: bool) -> None:
        super().__init__(name, HITS, fail, spent_on_failure_usd=0.03)
        self.clock = clock
        self.delays = list(delays)

    async def search(self, request: SearchRequest) -> SearchResponse:
        self.clock.advance(self.delays.pop(0))
        return await super().search(request)


def test_the_question_set_is_drawn_the_same_way_every_time(tmp_path: Path) -> None:
    kb = research_kb()
    questions = build_questions(kb)
    assert questions == build_questions(kb)
    edges = {e.edge_id: e for e in kb.edges_between([e.entity_id for e in kb.list_entities()])}
    for question in questions:
        assert group_of(edges[question.edge_id]) == question.group
        assert question.include_domains[0] == "sec.gov"
        assert all(len(q.split()) <= MAX_QUERY_WORDS for q in question.queries)
    groups = [q.group for q in questions]
    assert all(0 < groups.count(g) <= GROUP_SIZE for g in ("disclosed", "undisclosed", "rival"))
    path = tmp_path / "questions.jsonl"
    save_questions(path, questions)
    assert load_questions(path) == questions


async def test_the_report_counts_hits_by_reason_cost_and_latency(tmp_path: Path) -> None:
    clock = FakeClock()
    questions = build_questions(research_kb())[:3]
    good = TimedProvider(clock, [1.0, 3.0, 2.0], "parallel", fail=False)
    bad = TimedProvider(clock, [0.5] * 3, "anthropic", fail=True)
    report = await run_bakeoff(questions, [good, bad], 5.0, clock)
    first, second = report.providers
    assert (first.provider, first.searched, first.failed) == ("parallel", 3, 0)
    assert (first.hits, first.admitted, first.dropped_off_host, first.dropped_late) == (12, 6, 3, 3)
    assert first.admitted_undated == 3
    assert first.questions_with_admitted_hit == 3
    assert first.admitted_hit_rate == pytest.approx(0.5)
    assert first.cost_usd == pytest.approx(0.015)
    assert first.cost_per_search_usd == pytest.approx(0.005)
    assert first.cost_per_admitted_hit_usd == pytest.approx(0.0025)
    assert (first.median_latency_s, first.max_latency_s) == (2.0, 3.0)
    assert (second.searched, second.failed, second.hits) == (0, 3, 0)
    assert second.cost_usd == pytest.approx(0.09)
    assert second.cost_per_admitted_hit_usd is None
    assert second.admitted_hit_rate == 0.0
    assert good.requests == bad.requests
    assert {r.published_before for r in good.requests} == {date(2026, 12, 4)}
    assert good.closed
    assert bad.closed
    written = write_report(report, tmp_path / "run")
    saved = BakeoffReport.model_validate_json((written / "report.json").read_text("utf-8"))
    assert saved == report
    assert "| parallel | 3 (0) | 12 | 6 | 50% |" in (written / "report.md").read_text("utf-8")


async def test_a_provider_stops_at_the_cost_cap() -> None:
    clock = FakeClock()
    provider = FakeSearchProvider("parallel", HITS, price_usd=0.005)
    report = await run_bakeoff(build_questions(research_kb())[:3], [provider], 0.012, clock)
    result = report.providers[0]
    assert (result.searched, len(provider.requests)) == (2, 2)
    assert result.cost_usd == pytest.approx(0.010)
    assert result.stopped is not None
