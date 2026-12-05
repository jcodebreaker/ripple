import math
from dataclasses import replace
from datetime import date

import numpy as np
import pytest

from ripple_contracts.enums import EventSeries, EventWindow, ShockClass
from ripple_contracts.models import AnalogueSet, EventReaction, EventRecord, ScenarioSpec
from ripple_contracts.refs import ANALOGUES
from ripple_engine.kernels.hub_reaction import (
    analogue_events,
    distance,
    fit_window,
    hub_reaction,
    magnitude_scale,
    reaction_stats,
    shock_features,
)
from ripple_engine.params.registry import LEGACY
from ripple_engine.params.windows import Window
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import mean_draws
from ripple_engine.simulate.run import channel_context


def event(event_id: str, features: dict[str, str], z: float) -> EventRecord:
    return EventRecord(
        event_id=event_id,
        shock_class=ShockClass.KEY_PERSON_DEPARTURE,
        entity_id=None,
        yf_symbol="X",
        name="Synthetic",
        event_date=date(2020, 1, 2),
        features=features,
        source_url="https://example.com",
        quote="Synthetic event.",
        reactions=[
            EventReaction(
                window=EventWindow.REACTION_1,
                series=EventSeries.FIRM,
                car_pct=z,
                z=z,
                sigma_daily=0.02,
            )
        ],
    )


def test_distance_counts_shared_keys_that_differ() -> None:
    assert distance({"a": "x", "b": "y", "c": "z"}, {"a": "x", "b": "n", "d": "q"}) == 1


def test_fit_window_matches_hand_computation() -> None:
    features = {"onset": "sudden"}
    events = [
        event("e1", {"onset": "sudden"}, -3.0),
        event("e2", {"onset": "sudden"}, -1.0),
        event("e3", {"onset": "planned"}, 1.0),
    ]
    fit = fit_window(events, events, features, Window.FIRM_REACTION, 1.0, 5.0)
    w = np.array([1.0, 1.0, math.exp(-1.0)])
    z = np.array([-3.0, -1.0, 1.0])
    n_eff = w.sum() ** 2 / (w**2).sum()
    mu_a = float((w * z).sum() / w.sum())
    s_a = math.sqrt(float((w * (z - mu_a) ** 2).sum() / w.sum()))
    assert fit.mu == pytest.approx((n_eff * mu_a + 5.0 * z.mean()) / (n_eff + 5.0))
    assert fit.scale == pytest.approx(max(s_a, 0.5) * math.sqrt(1 + 1 / n_eff))
    assert fit.df == pytest.approx(max(n_eff - 1, 2.5))
    assert not fit.fallback


def test_few_events_fall_back() -> None:
    events = [event("e1", {}, -3.0), event("e2", {}, -1.0)]
    fit = fit_window(events, events, {}, Window.FIRM_REACTION, 1.0, 5.0)
    assert (fit.mu, fit.scale, fit.df, fit.fallback) == (0.0, 1.5, 2.5, True)
    assert fit_window(events * 2, events, {}, Window.SECTOR_DRIFT, 1.0, 5.0).fallback


def test_reaction_stats_and_analogue_subset(key_spec: ScenarioSpec) -> None:
    stats = reaction_stats(key_spec, 1.0, 5.0)
    assert stats.n_events == 6
    assert not stats.few
    assert stats.windows[Window.FIRM_REACTION].mu < 0.0
    subset = AnalogueSet(event_ids=[key_spec.events[0].event_id])
    slots = [
        s.model_copy(update={"analogues": subset}) if s.slot_id == str(ANALOGUES) else s
        for s in key_spec.slots
    ]
    narrowed = key_spec.model_copy(update={"slots": slots})
    assert len(analogue_events(narrowed)) == 1
    assert reaction_stats(narrowed, 1.0, 5.0).few
    unslotted = key_spec.model_copy(
        update={"slots": [s for s in key_spec.slots if s.slot_id != str(ANALOGUES)]}
    )
    assert len(analogue_events(unslotted)) == 6


def test_shock_features_fill_typed_fields(key_spec: ScenarioSpec) -> None:
    shock = key_spec.shock.model_copy(update={"features": {}})
    assert shock_features(shock) == {"onset": "sudden", "successor": "unnamed"}
    assert shock_features(key_spec.shock)["founder"] == "yes"


def test_magnitude_scale() -> None:
    m = np.array([0.0, 0.01, 0.2, 0.4, 2.0])
    ref = np.full(5, 0.2)
    assert np.allclose(magnitude_scale("relative", m, ref), [0.0, 0.25, 1.0, 2.0, 3.0])
    assert np.all(magnitude_scale("unsized", m, ref) == 1.0)


def test_hub_reaction(key_spec: ScenarioSpec) -> None:
    model = compile_model(key_spec, LEGACY)
    draws = mean_draws(model)
    z = {**draws.z, Window.FIRM_REACTION: np.array([-2.0]), Window.FIRM_DRIFT: np.array([-0.5])}
    given = replace(channel_context(model, replace(draws, z=z)), kept=np.array([0.5]))
    moves = hub_reaction(given)
    sigma = 0.48 / math.sqrt(252) * 100
    assert moves.reaction[0] == pytest.approx(-2.0 * sigma * 0.5)
    assert moves.drift[0] == pytest.approx(-0.5 * sigma * math.sqrt(20) * 0.5)
