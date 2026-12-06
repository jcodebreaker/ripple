from datetime import date

import numpy as np
import pytest

from ripple_contracts.world import MARKET_SYMBOL, Channel, Horizon, WorldSpec, world_spec_hash
from ripple_testing.world_fakes import (
    FAKE_AS_OF,
    FAKE_SOURCE,
    PANEL_START,
    fake_catalogue,
    fake_library,
    fake_planted,
)
from ripple_testing.world_fixture import (
    SENSITIVITY_SESSIONS,
    channel_estimate,
    channel_series,
    fixture_panel,
    make_world_spec,
    market_part,
    us_iran_conflict_specs,
    us_iran_event,
)
from ripple_testing.world_prices import (
    START_LEVEL,
    Planted,
    PlantedEvent,
    business_days,
    synthetic_panel,
)

FIXTURE_HASHES = {
    "de_escalation": "29943765e1c88c1a03b353859a510f62e41c62e73ed289baf0befeea44bcbf05",
    "escalation": "84d5d7355d49aca8a3800b03941eae0d2cfec3c58d6eeaa5ff845c2b83cc2a39",
    "yours": "acf762df1cf744f6e1215163d8562bb8dedaa07106679d9598273b097db97acc",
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
    paths = {
        Channel.EQUITY_RISK: (-0.02, -0.03, -0.01),
        Channel.OIL: (0.05, 0.08, 0.02),
        Channel.RATES: (-0.10, -0.15, -0.05),
    }
    planted = Planted(
        yardstick_betas={"BZ=F": 0.3, "^TNX": 3.0},
        exposures={"ZZNA": {Channel.EQUITY_RISK: 1.2, Channel.OIL: -0.7}},
        events=[PlantedEvent("planted", DAY, paths, {"ZZNA": -0.03})],
    )
    panel = synthetic_panel(planted, business_days(date(2020, 3, 2), date(2020, 4, 30)), 1, 0.0)
    sums = {
        s: [panel.window_sum(panel.changes(s), DAY, n) for n in (1, 5, 20)]
        for s in (MARKET_SYMBOL, "BZ=F", "^TNX", "ZZNA")
    }
    assert sums[MARKET_SYMBOL] == pytest.approx([-0.02, -0.03, -0.01])
    assert sums["BZ=F"] == pytest.approx(
        [0.3 * m + o for m, o in zip(sums[MARKET_SYMBOL], paths[Channel.OIL], strict=True)]
    )
    assert sums["^TNX"] == pytest.approx(
        [3.0 * m + r for m, r in zip(sums[MARKET_SYMBOL], paths[Channel.RATES], strict=True)]
    )
    stock = [
        1.2 * m - 0.7 * o - 0.03
        for m, o in zip(sums[MARKET_SYMBOL], paths[Channel.OIL], strict=True)
    ]
    assert sums["ZZNA"] == pytest.approx(stock)
    assert panel.closes["^TNX"][-1] == pytest.approx(START_LEVEL + 3.0 * -0.01 - 0.05)


def test_fixture_channel_series_are_uncorrelated_with_the_market() -> None:
    panel = fixture_panel()
    end = FAKE_AS_OF
    stop = panel.position(end) + 1
    market = panel.changes(MARKET_SYMBOL)[stop - SENSITIVITY_SESSIONS : stop]
    for channel in Channel:
        if channel is Channel.EQUITY_RISK:
            continue
        series = channel_series(panel, channel, end)[stop - SENSITIVITY_SESSIONS : stop]
        assert abs(np.corrcoef(series, market)[0, 1]) < 1e-9
    raw = panel.changes("BZ=F")[stop - SENSITIVITY_SESSIONS : stop]
    assert np.corrcoef(raw, market)[0, 1] > 0.2


def test_pure_beta_target_is_its_market_part_and_oil_does_not_leak_market() -> None:
    spec = next(s for s in us_iran_conflict_specs() if s.version.version_id == "yours")
    for event in spec.analogues:
        for horizon in Horizon:
            args = (spec, "stk_meridian_bank", event.event_id, horizon)
            assert channel_estimate(*args) == market_part(*args)
            oil = (spec, "stk_harbor_petroleum", event.event_id, horizon)
            extra = channel_estimate(*oil) - market_part(*oil)
            move = next(
                m for m in spec.channel_moves if m.event_id == event.event_id and m.channel == "oil"
            )
            prior = next(p for p in spec.channel_priors if p.channel == "oil")
            assert extra == pytest.approx(0.8 * move.move.at(horizon) * prior.swing.at(horizon))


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
