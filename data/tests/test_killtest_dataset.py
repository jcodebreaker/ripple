import numpy as np
import pytest

from ripple_contracts.enums import Calendar, EdgeType, RoleClass
from ripple_contracts.models import Entity
from ripple_data.killtest import dataset
from ripple_data.killtest.dataset import THRESHOLD, HubDayBuilder
from ripple_data.killtest.evaluate import predict
from ripple_data.killtest.graph import build_graph
from ripple_data.killtest.models import Fit, FloatArray, Options
from ripple_data.market.factors import PricePanel
from ripple_data.market.frames import FloatSeries
from ripple_data.market.returns import GAP, ewma_std
from ripple_testing.data import make_edge, synthetic_closes

US_NAMES = [f"U{i:02d}" for i in range(26)]
TW_NAMES = ["1111.TW", "2222.TW"]
JUMP_DAY, MACRO_DAY, LATE_DAY = 420, 450, 500


def _entity(symbol: str, hub: bool = False) -> Entity:
    calendar = Calendar.TW if symbol.endswith(".TW") else Calendar.US
    return Entity(
        entity_id=symbol.lower(),
        name=symbol,
        short_name=symbol,
        ticker=symbol,
        yf_symbol=symbol,
        country="US",
        calendar=calendar,
        currency="USD",
        role="test",
        role_class=RoleClass.COMPONENTS,
        is_hub=hub,
    )


def _bump(series: FloatSeries, position: int, size: float) -> FloatSeries:
    factor = np.ones(len(series))
    factor[position:] = np.exp(size)
    return series * factor


@pytest.fixture(scope="module")
def builder() -> HubDayBuilder:
    closes = synthetic_closes(dict.fromkeys(["HA", "HB", *US_NAMES, *TW_NAMES], 1.0), days=600)
    closes["HA"] = _bump(_bump(closes["HA"], JUMP_DAY, 0.12), LATE_DAY, -0.10)
    closes["HB"] = _bump(_bump(closes["HB"], JUMP_DAY, 0.07), MACRO_DAY, 0.12)
    closes["SPY"] = _bump(closes["SPY"], MACRO_DAY, 0.08)
    closes.pop("^TWII")
    closes["^TWII"] = closes["SPY"].copy()
    entities = [_entity("HA", True), _entity("HB", True)]
    entities += [_entity(s) for s in [*US_NAMES, *TW_NAMES, "NOPRICES"]]
    stamps = closes["SPY"].index
    earnings = {"ha": [stamps[LATE_DAY - 1].date()], "hb": [stamps[-1].date()]}
    return HubDayBuilder(PricePanel(closes), entities, earnings)


def test_day_sets_split_candidates_by_score_and_date(
    builder: HubDayBuilder, monkeypatch: pytest.MonkeyPatch
) -> None:
    stamps = builder.us_index
    sets = builder.day_sets()
    chosen = {d: h for _, h, d in sets.development + sets.holdout}
    assert chosen[stamps[JUMP_DAY].date()] == "ha"
    assert stamps[MACRO_DAY].date() not in chosen
    assert chosen[stamps[LATE_DAY].date()] == "ha"
    assert sets.threshold == THRESHOLD
    assert sets.forward == []
    assert "noprices" not in builder.names
    assert builder.hubs == ["ha", "hb"]
    everything = builder.candidates(sets.threshold)
    monkeypatch.setattr(dataset, "DEVELOPMENT_DAYS", 1)
    monkeypatch.setattr(dataset, "REGISTERED", stamps[LATE_DAY - 1].date())
    split = builder.day_sets()
    assert split.development == [everything[0]]
    assert all(c[2] <= dataset.REGISTERED for c in split.holdout)
    assert all(c[2] > dataset.REGISTERED for c in split.forward)
    assert len(split.development + split.holdout + split.forward) == len(everything)


def test_observation_targets_and_flags(builder: HubDayBuilder) -> None:
    stamps = builder.us_index
    late, gaps = builder.observe("ha", stamps[LATE_DAY].date(), 5.0)
    assert gaps == 0
    assert late.hub_day.earnings is True
    assert late.hub_day.ar_hub < -5
    assert len(late.names) == 29
    assert late.asian.sum() == 2
    assert late.hub_name.sum() == 1
    position = late.names.index("1111.tw")
    model = builder.panel.us_market_model("1111.TW", Calendar.TW)
    expected = (model.ar.iloc[LATE_DAY] + model.ar.iloc[LATE_DAY + 1]) * 100
    assert late.y[position] == pytest.approx(expected)
    local = builder.panel.model("1111.TW", Calendar.TW).ar
    assert late.y[position] != pytest.approx(
        (local.iloc[LATE_DAY] + local.iloc[LATE_DAY + 1]) * 100
    )
    early, _ = builder.observe("ha", stamps[JUMP_DAY].date(), 5.0)
    assert early.hub_day.earnings is False


def test_other_hubs_with_their_own_earnings_leave_the_scored_set(builder: HubDayBuilder) -> None:
    last = builder.us_index[-1].date()
    busy, _ = builder.observe("ha", last, 1.0)
    assert "hb" not in busy.names
    quiet, _ = builder.observe("ha", builder.us_index[JUMP_DAY].date(), 1.0)
    assert "hb" in quiet.names
    assert builder.excluded("ha", last) == {"ha", "hb"}


def test_thin_days_are_skipped_and_counted(
    builder: HubDayBuilder, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidates = builder.day_sets().development[:3]
    monkeypatch.setattr(dataset, "MIN_NAMES", 1000)
    observed = builder.observe_all(candidates)
    assert observed.days == []
    assert observed.thin == 3


def _predictions(closes: dict[str, FloatSeries], day_index: int) -> dict[str, FloatArray]:
    entities = [_entity("HA", True), _entity("HB", True)]
    entities += [_entity(s) for s in [*US_NAMES, *TW_NAMES]]
    panel = PricePanel(closes)
    built = HubDayBuilder(panel, entities, {})
    day = built.us_index[day_index].date()
    observed, _ = built.observe("ha", day, 4.0)
    ids = sorted({e.entity_id for e in entities})
    edges = [
        make_edge("ha", name, kind, 0.2, 0.9)
        for name, kind in zip(
            ["u01", "u02", "u03", "1111.tw"],
            [EdgeType.SUPPLIER, EdgeType.SUPPLIER, EdgeType.CUSTOMER, EdgeType.RIVAL],
            strict=True,
        )
    ]
    graph = build_graph(ids, edges, 0.5)
    fit = Fit(
        {"supplier": 0.5, "customer": 0.3, "rival": 0.1}, {}, {}, {"ha": 0.2}, {}, {}, 0.1, 0.0
    )
    predictions = predict(observed, graph, fit, Options())
    return {k: v for k, v in predictions.items() if k != "B1*"} | {"beta": observed.beta_theme}


def test_predictions_never_look_ahead() -> None:
    closes = synthetic_closes(dict.fromkeys(["HA", "HB", *US_NAMES, *TW_NAMES], 1.0), days=600)
    closes["HA"] = _bump(closes["HA"], JUMP_DAY, 0.12)
    closes["^TWII"] = closes["SPY"].copy()
    before = _predictions(closes, JUMP_DAY)
    rng = np.random.default_rng(3)
    shaken = {}
    for symbol, series in closes.items():
        factor = np.ones(len(series))
        factor[JUMP_DAY + 1 :] = np.exp(rng.normal(0, 0.05, len(series) - JUMP_DAY - 1))
        shaken[symbol] = series * factor
    after = _predictions(shaken, JUMP_DAY)
    for key, values in before.items():
        assert after[key] == pytest.approx(values), key


def _shift_return(series: FloatSeries, position: int, size: float) -> FloatSeries:
    return _bump(_bump(series, position, size), position + 1, -size)


def _jump_world() -> dict[str, FloatSeries]:
    closes = synthetic_closes(dict.fromkeys(["HA", "HB", *US_NAMES, *TW_NAMES], 1.0), days=600)
    closes["HA"] = _bump(closes["HA"], JUMP_DAY, 0.12)
    closes["^TWII"] = closes["SPY"].copy()
    return closes


def test_day_d_returns_of_the_names_never_reach_betas_or_b1() -> None:
    closes = _jump_world()
    before = _predictions(closes, JUMP_DAY)
    rng = np.random.default_rng(11)
    shaken = dict(closes)
    for symbol in [*US_NAMES, *TW_NAMES]:
        shaken[symbol] = _shift_return(closes[symbol], JUMP_DAY, float(rng.normal(0, 0.08)))
    after = _predictions(shaken, JUMP_DAY)
    for key in ("beta", "B1", "B2", "M"):
        assert after[key] == pytest.approx(before[key]), key


def test_beta_window_ends_21_sessions_before_the_day() -> None:
    closes = _jump_world()

    def beta_at_jump(changed_position: int) -> float:
        moved = dict(closes)
        moved["U01"] = _shift_return(closes["U01"], changed_position, 0.3)
        model = PricePanel(moved).us_market_model("U01", Calendar.US)
        return float(model.beta_theme.iloc[JUMP_DAY])

    base = float(PricePanel(closes).us_market_model("U01", Calendar.US).beta_theme.iloc[JUMP_DAY])
    assert GAP == 21
    for inside_gap in (JUMP_DAY - GAP + 1, JUMP_DAY - 1, JUMP_DAY):
        assert beta_at_jump(inside_gap) == pytest.approx(base)
    assert beta_at_jump(JUMP_DAY - GAP) != pytest.approx(base)


def test_hub_score_sigma_stops_the_day_before(builder: HubDayBuilder) -> None:
    ar = builder.hub_series["ha"].ar
    expected = abs(float(ar.iloc[JUMP_DAY])) / float(ewma_std(ar).iloc[JUMP_DAY - 1])
    with_day = abs(float(ar.iloc[JUMP_DAY])) / float(ewma_std(ar).iloc[JUMP_DAY])
    score = float(builder.scores("ha").iloc[JUMP_DAY])
    assert score == pytest.approx(expected)
    assert score > 1.5 * with_day
