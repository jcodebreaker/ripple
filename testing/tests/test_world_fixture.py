from datetime import date

import numpy as np
import pytest

from ripple_contracts.world import MARKET_SYMBOL, Channel, WorldSpec, world_spec_hash
from ripple_testing.world_fakes import (
    FAKE_AS_OF,
    FAKE_SOURCE,
    PANEL_START,
    fake_catalogue,
    fake_library,
    fake_planted,
)
from ripple_testing.world_fixture import make_world_spec, us_iran_conflict_specs, us_iran_event
from ripple_testing.world_prices import (
    Planted,
    PlantedEvent,
    business_days,
    synthetic_panel,
)

FIXTURE_HASHES = {
    "de_escalation": "c62582f2e93061f2c80b4fe340cf72aff248ebfe86973e62cedccbe5c26f080c",
    "escalation": "eea22d122ec8da0f817c65d676fd9499e727b211ab92dba9999aaa635106423d",
    "yours": "fc4b721a446bcc1b71e6e30e862d66208a25f1142824578d3a4924371cfcc7bb",
}
DAY = date(2020, 3, 4)


def test_synthetic_panel_is_seeded() -> None:
    sessions = business_days(PANEL_START, FAKE_AS_OF)
    first = synthetic_panel(fake_planted(), sessions, seed=7)
    again = synthetic_panel(fake_planted(), sessions, seed=7)
    other = synthetic_panel(fake_planted(), sessions, seed=8)
    assert all(np.array_equal(first.closes[s], again.closes[s]) for s in first.closes)
    assert not np.array_equal(first.closes["ZZNA"], other.closes["ZZNA"])


def test_synthetic_panel_plants_market_channel_and_event_responses() -> None:
    shocks = {Channel.EQUITY_RISK: -0.02, Channel.OIL: 0.05}
    planted = Planted(
        yardstick_betas={"BZ=F": 0.3},
        exposures={"ZZNA": {Channel.EQUITY_RISK: 1.2, Channel.OIL: -0.7}},
        events=[PlantedEvent("planted", DAY, shocks, {"ZZNA": -0.03})],
    )
    panel = synthetic_panel(planted, business_days(date(2020, 3, 2), date(2020, 3, 6)), 1, 0.0)
    at = panel.position(DAY)
    market = panel.log_returns(MARKET_SYMBOL)[at]
    oil = panel.log_returns("BZ=F")[at]
    stock = panel.log_returns("ZZNA")[at]
    assert market == pytest.approx(-0.02)
    assert oil == pytest.approx(0.3 * -0.02 + 0.05)
    assert stock == pytest.approx(1.2 * -0.02 - 0.7 * 0.05 - 0.03)
    assert panel.log_returns("ZZNA")[at + 1] == 0.0


def test_us_iran_fixture_is_synthetic_deterministic_and_one_spec_per_version() -> None:
    specs = us_iran_conflict_specs()
    assert {s.version.version_id: s.input_hash for s in specs} == FIXTURE_HASHES
    rebuilt = make_world_spec(us_iran_event(), "yours", fake_catalogue(), fake_library())
    assert rebuilt.input_hash == FIXTURE_HASHES["yours"] == world_spec_hash(rebuilt)
    for spec in specs:
        assert WorldSpec.model_validate_json(spec.model_dump_json()) == spec
        assert all(a.source_url.startswith(FAKE_SOURCE) for a in spec.analogues)
        stocks = [t.row.symbol for t in spec.targets if t.row.kind == "stock"]
        assert stocks
        assert all(s.startswith("ZZ") for s in stocks)
