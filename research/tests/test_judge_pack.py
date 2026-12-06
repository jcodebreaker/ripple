from datetime import UTC, date, datetime, timedelta

import pytest

from ripple_contracts.enums import PackMode
from ripple_contracts.models import MarketState
from ripple_research.judge.pack import hub_day_input, hub_day_window, hypothetical_input
from ripple_research.judge.tickets import Ticket
from ripple_testing import InMemoryKB, make_spec
from ripple_testing.judging import AllFilings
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
    ],
    ids=["dst-starts", "dst-ends", "after-a-holiday", "winter"],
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
