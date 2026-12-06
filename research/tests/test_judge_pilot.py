from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel

from ripple_contracts.judgement import seal_matches_freeze
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.judge.pack import hub_day_window
from ripple_research.judge.pilot import DayMode, DayServices, run_days
from ripple_research.judge.runner import default_config, judge_manifest
from ripple_research.judge.schemas import JudgeBatchOutput, RecallAnswer
from ripple_research.judge.seal import SealError, SealWriter, chain
from ripple_research.judge.tickets import Ticket
from ripple_testing import InMemoryKB, make_spec
from ripple_testing.fake_judgement import FAKE_FREEZE
from ripple_testing.judging import AllFilings
from ripple_testing.research import FakeClock, research_kb_data

OPUS = "claude-opus-5-5"
FREEZE = FAKE_FREEZE.model_copy(update={"judge": judge_manifest(default_config())})
SIGN_RULES = {k.id: k.sign for k in make_spec().registry.link_kinds}
CLEAR = [date(2026, 8, 27), date(2026, 11, 9)]


class Scripted:
    def __init__(self, knows: Literal["yes", "no"]) -> None:
        self.knows = knows
        self.keys: list[str] = []

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        self.keys.append(request.key)
        if request.output_type is RecallAnswer:
            payload: object = {"knows": self.knows, "direction": "down"}
        else:
            assert request.output_type is JudgeBatchOutput
            payload = {"links": [], "sector": None}
        output = request.output_type.model_validate(payload)
        return CallResult(output=output, model=OPUS, served_model=OPUS)

    async def aclose(self) -> None:
        return None


def ticket(day: date, hub: str = "nvda") -> Ticket:
    return Ticket(hub=hub, date=day, direction="down", earnings=False, score_bucket="top")


def services(backend: Scripted, days: list[date]) -> DayServices:
    accepted = [hub_day_window(d)[1] - timedelta(hours=1) for d in days]
    return DayServices(
        graph=InMemoryKB(research_kb_data()),
        filings=AllFilings(accepted),
        backend=backend,
        clock=FakeClock(),
        sign_rules=SIGN_RULES,
        baseline_signs={},
        freeze=FREEZE,
    )


async def test_pilot_days_are_sealed_once_in_one_chain(tmp_path: Path) -> None:
    days = [date(2026, 9, 9), date(2026, 9, 10)]
    tickets = [ticket(d) for d in days]
    writer = SealWriter(tmp_path)
    report = await run_days(services(Scripted("no"), days), tickets, writer, "pilot", False)
    records = chain(tmp_path)
    assert [r.day for r in records] == days
    assert all(seal_matches_freeze(r, FREEZE) for r in records)
    assert [d.informed for d in report.days] == [True, True]
    with pytest.raises(SealError):
        await run_days(services(Scripted("no"), days), tickets, writer, "pilot", False)


@pytest.mark.parametrize(
    ("mode", "day", "sealed_before"),
    [
        ("pilot", date(2026, 6, 30), False),
        ("gauge", date(2026, 7, 1), False),
        ("gauge", date(2026, 6, 30), True),
    ],
    ids=["pilot-before-cutoff", "gauge-after-cutoff", "gauge-twice"],
)
async def test_days_on_the_wrong_side_of_the_cutoff_are_refused(
    tmp_path: Path, mode: DayMode, day: date, sealed_before: bool
) -> None:
    writer = SealWriter(tmp_path)
    if sealed_before:
        earlier = date(2026, 6, 29)
        await run_days(services(Scripted("no"), [earlier]), [ticket(earlier)], writer, "gauge")
    backend = Scripted("no")
    with pytest.raises(SealError):
        await run_days(services(backend, [day]), [ticket(day)], writer, mode)
    assert backend.keys == []


async def test_a_model_that_remembers_the_days_judges_nothing(tmp_path: Path) -> None:
    tickets = [ticket(d) for d in CLEAR] + [ticket(date(2026, 9, 9), "meta")]
    backend = Scripted("yes")
    days = [t.date for t in tickets]
    report = await run_days(services(backend, days), tickets, SealWriter(tmp_path), "pilot")
    assert report.contaminated
    assert report.probed == 3
    assert all(k.startswith("recall_probe:") for k in backend.keys)
    assert not list(tmp_path.glob("*.json"))
