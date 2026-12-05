from datetime import date, timedelta
from typing import cast

import pytest

from ripple_contracts.enums import Calendar
from ripple_data.errors import DataError
from ripple_data.kb.store import SqliteKB
from ripple_data.killtest import dataset
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.dataset import DaySets, HubDayBuilder
from ripple_data.killtest.runner import Context, forward_inputs, holdout_candidates
from ripple_data.market.factors import PricePanel
from ripple_data.market.frames import FloatSeries
from ripple_testing.data import synthetic_closes
from ripple_testing.data_forward import bump, entity, forward_closes, forward_world


def _drop(series: FloatSeries, position: int) -> FloatSeries:
    keep = [i for i in range(len(series)) if i != position % len(series)]
    return series.iloc[keep]


def test_range_sigma_stops_the_day_before() -> None:
    closes = forward_closes()
    before = forward_world(closes)
    day = before.us_index[500].date()
    closes["N25"] = bump(closes["N25"], 500, 0.3)
    after = forward_world(closes)
    assert after.sigma_at("n25", day) == pytest.approx(before.sigma_at("n25", day))
    later = before.us_index[501].date()
    assert after.sigma_at("n25", later) != pytest.approx(before.sigma_at("n25", later))


def test_a_day_waits_for_every_name_that_traded_the_session_before() -> None:
    closes = forward_closes()
    closes["N03"] = _drop(closes["N03"], -3)
    closes["N04"] = _drop(closes["N04"], -10)
    builder = forward_world(closes)
    stamps = builder.us_index
    assert builder.missing(stamps[-3].date()) == ["n03"]
    assert not builder.ready(stamps[-3].date())
    assert builder.missing(stamps[-10].date()) == ["n04"]
    assert builder.sessions_after(stamps[-10].date()) == 9
    assert builder.ready(stamps[-10].date())
    assert builder.missing(stamps[-2].date()) == []
    assert builder.ready(stamps[-2].date())
    saturday = stamps[-2].date() + timedelta(days=(5 - stamps[-2].weekday()) % 7)
    assert not builder.ready(saturday)


def test_asian_names_need_the_next_session_unless_their_market_was_shut() -> None:
    closes = synthetic_closes(dict.fromkeys(["HA", "U1", "1111.TW"], 1.0), days=400)
    closes["^TWII"] = _drop(closes["SPY"].copy(), -4)
    closes["1111.TW"] = _drop(closes["1111.TW"], -4)
    tw = entity("1111.TW").model_copy(update={"calendar": Calendar.TW})
    builder = HubDayBuilder(PricePanel(closes), [entity("HA", True), entity("U1"), tw], {})
    stamps = builder.us_index
    assert builder.missing(stamps[-1].date()) == ["1111.tw"]
    assert not builder.ready(stamps[-1].date())
    assert builder.missing(stamps[-2].date()) == []
    assert builder.missing(stamps[-4].date()) == []


def test_the_registration_day_is_in_neither_set(monkeypatch: pytest.MonkeyPatch) -> None:
    builder = forward_world()
    everything = builder.candidates(dataset.THRESHOLD)
    middle = sorted(everything, key=lambda c: c[2])[len(everything) // 2]
    monkeypatch.setattr(dataset, "DEVELOPMENT_DAYS", 1)
    monkeypatch.setattr(dataset, "REGISTERED", middle[2])
    sets = builder.day_sets()
    assert middle not in sets.development + sets.holdout + sets.forward
    assert len(sets.development + sets.holdout + sets.forward) == len(everything) - 1
    assert all(c[2] < middle[2] for c in sets.holdout)
    assert all(c[2] > middle[2] for c in sets.forward)


def test_forward_refits_on_development_plus_the_stored_holdout_days() -> None:
    stored: dict[str, object] = {
        "block": {
            "result": {
                "days": [
                    {"hub": "ha", "date": "2026-11-09", "score": 4.377},
                    {"hub": "hb", "date": "2026-10-19", "score": 3.5},
                ]
            }
        }
    }
    holdout = holdout_candidates(stored)
    assert holdout == [(4.377, "ha", date(2026, 11, 9)), (3.5, "hb", date(2026, 10, 19))]
    with pytest.raises(DataError):
        holdout_candidates({"block": {}})
    development = [(5.0, "ha", date(2025, 1, 2))]
    forward = [(3.2, "hb", date(2026, 12, 7))]
    builder = forward_world()
    context = Context(
        ids=["ha"],
        hubs={"ha"},
        builder=builder,
        sets=DaySets(3.0, development, holdout, forward),
        source=GraphSource(["ha"], []),
    )
    inputs = forward_inputs(cast(SqliteKB, None), context)
    assert inputs.past == development + holdout
    assert inputs.forward == forward


def test_asian_names_still_count_as_trading_after_a_us_holiday() -> None:
    closes = synthetic_closes(dict.fromkeys(["HA", "U1", "1111.TW"], 1.0), days=400)
    sessions = closes["SPY"].index
    holiday = len(sessions) - 4
    for symbol in ("SPY", "SOXX", "HA", "U1"):
        closes[symbol] = _drop(closes[symbol], holiday)
    closes["1111.TW"] = closes["1111.TW"].iloc[: len(sessions) - 2]
    tw = entity("1111.TW").model_copy(update={"calendar": Calendar.TW})
    builder = HubDayBuilder(PricePanel(closes), [entity("HA", True), entity("U1"), tw], {})
    after_holiday = sessions[holiday + 1]
    assert (
        builder.names["1111.tw"].ar.loc[after_holiday]
        != builder.names["1111.tw"].ar.loc[after_holiday]
    )
    day = sessions[holiday + 2].date()
    assert builder.missing(day) == ["1111.tw"]
    assert not builder.ready(day)
    assert builder.missing(sessions[holiday - 1].date()) == []
