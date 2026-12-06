from functools import cache

import numpy as np
import pandas as pd
import pytest

from ripple_contracts.world import Basis, Channel, Sensitivity
from ripple_data.world import MappingPrices, WorldPanel
from ripple_data.world.moves import channel_priors, preferred_priors
from ripple_data.world.sensitivity import PRIOR_SESSIONS, ridge, sensitivities
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_planted
from ripple_testing.world_fixture import fixture_panel

TOLERANCE = 0.12


def _fit(prices: MappingPrices) -> dict[str, Sensitivity]:
    world = WorldPanel(prices, FAKE_AS_OF)
    priors = preferred_priors(channel_priors(world))
    catalogue = fake_catalogue()
    return {catalogue.row(s.target_id).symbol: s for s in sensitivities(world, catalogue, priors)}


@cache
def _fitted() -> dict[str, Sensitivity]:
    panel = fixture_panel()
    return _fit(MappingPrices.from_arrays(panel.sessions, panel.closes))


def test_planted_sensitivities_are_recovered_with_shrinkage_toward_the_sector() -> None:
    fitted = _fitted()
    planted = fake_planted().exposures
    catalogue = fake_catalogue()
    sector_symbol = {r.symbol: catalogue.row(r.sector).symbol for r in catalogue.rows if r.sector}
    for symbol, exposures in planted.items():
        found = fitted[symbol]
        assert found.basis is Basis.OWN
        assert found.window_end == FAKE_AS_OF
        assert found.n_sessions == 500
        weight = PRIOR_SESSIONS / found.n_sessions if symbol in sector_symbol else 0.0
        sector = planted.get(sector_symbol.get(symbol, ""), {})
        for channel in Channel:
            truth = exposures.get(channel, 0.0)
            expected = (truth + weight * sector.get(channel, 0.0)) / (1.0 + weight)
            assert found.coefficients.get(channel, 0.0) == pytest.approx(expected, abs=TOLERANCE)
    assert fitted["ZZNA"].shrinkage.toward == "sec_industrials"
    assert fitted["XLE"].shrinkage.ridge_lambda == 0.0


def test_a_pure_beta_name_has_no_channel_exposure_after_orthogonalisation() -> None:
    bank = _fitted()["ZZMB"]
    assert fake_planted().exposures["ZZMB"] == {Channel.EQUITY_RISK: 1.0}
    assert bank.coefficients[Channel.EQUITY_RISK] == pytest.approx(1.0, abs=0.05)
    others = [v for c, v in bank.coefficients.items() if c is not Channel.EQUITY_RISK]
    assert len(others) >= 8
    assert max(abs(v) for v in others) < TOLERANCE
    assert 2.0 < bank.residual.df <= 30.0
    assert bank.residual.scale == pytest.approx(0.012, rel=0.2)


def test_ridge_equals_least_squares_with_prior_pseudo_observations() -> None:
    rng = np.random.default_rng(11)
    columns = [Channel.EQUITY_RISK, Channel.OIL, Channel.RATES]
    x = rng.normal(0.0, [0.01, 0.02, 0.06], (300, 3))
    y = x @ np.array([1.1, -0.4, 0.05]) + rng.normal(0.0, 0.01, 300)
    prior = {Channel.EQUITY_RISK: 0.8, Channel.OIL: 0.3}
    xc, yc = x - x.mean(axis=0), y - y.mean()
    weights = np.sqrt(PRIOR_SESSIONS * np.mean(xc**2, axis=0))
    target = np.array([0.8, 0.3, 0.0])
    stacked_x = np.vstack([xc, np.diag(weights)])
    stacked_y = np.concatenate([yc, weights * target])
    reference = np.linalg.lstsq(stacked_x, stacked_y, rcond=None)[0]
    np.testing.assert_allclose(ridge(y, x, columns, prior), reference, rtol=1e-9, atol=1e-12)
    plain = np.linalg.lstsq(xc, yc, rcond=None)[0]
    assert np.abs(ridge(y, x, columns, prior) - plain).max() > 1e-3


def test_basis_tiers_follow_the_history_rungs() -> None:
    panel = fixture_panel()
    prices = MappingPrices.from_arrays(panel.sessions, panel.closes)
    cut = {}
    for symbol, keep in {"ZZHP": 300, "ZZNA": 120, "ZZAG": 40, "^RUT": 120}.items():
        closes = prices.closes(symbol)
        assert closes is not None
        cut[symbol] = closes.where(np.arange(len(closes)) >= len(closes) - keep)
    other = {s: c for s in panel.closes if (c := prices.closes(s)) is not None and s not in cut}
    fitted = _fit(MappingPrices({**other, **{s: c.dropna() for s, c in cut.items()}}))
    assert fitted["ZZHP"].basis is Basis.OWN
    assert fitted["ZZHP"].n_sessions == 299
    assert fitted["ZZNA"].basis is Basis.SECTOR
    assert fitted["ZZNA"].coefficients == fitted["XLI"].coefficients
    assert "ZZAG" not in fitted
    assert fitted["^RUT"].basis is Basis.MARKET
    assert set(fitted["^RUT"].coefficients) == {Channel.EQUITY_RISK}


def test_an_empty_store_gives_no_sensitivities() -> None:
    world = WorldPanel(MappingPrices({}), FAKE_AS_OF)
    assert sensitivities(world, fake_catalogue(), {}) == []
    only_market = MappingPrices(
        {"^GSPC": pd.Series([100.0, 101.0], index=pd.bdate_range("2026-12-03", periods=2))}
    )
    world = WorldPanel(only_market, FAKE_AS_OF)
    assert sensitivities(world, fake_catalogue(), preferred_priors(channel_priors(world))) == []
