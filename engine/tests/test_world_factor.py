import math

import numpy as np
import pytest

from ripple_contracts.world import (
    Channel,
    ChannelDirection,
    ChannelJudgement,
    ChannelModifier,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    channel_modifier,
    neutral_modifier,
)
from ripple_engine.kernels.factor import ChannelGate, FactorModel, FactorOutcome, simulate_factor
from ripple_engine.params.draws import Streams
from ripple_engine.world.result import band_unit, world_moves

RUNS = 10_000
SEED = 7
MOVE = (0.8, 1.5, 2.5)
SWING = (0.012, 0.027, 0.054)
RECORD = (0.031, -0.044, 0.120)
SESSIONS = (1, 5, 20)


def tiny(
    modifier: ChannelModifier | None = None,
    coefficient: float = 1.0,
    residual: float = 1e-12,
    df: float = 5.0,
    weight: float = 0.0,
    relative: bool = False,
) -> FactorModel:
    m = modifier or neutral_modifier()
    return FactorModel(
        channels=("oil",),
        target_ids=("target",),
        probabilities=np.array([1.0]),
        moves=np.array([[MOVE]]),
        present=np.array([[True]]),
        keep=1.0,
        prior_mean=np.zeros((1, 3)),
        prior_sd=np.ones((1, 3)),
        swing=np.array([SWING]),
        gate=ChannelGate(
            active=np.array([m.active]),
            p_reach=np.array([m.p_reach]),
            p_flip=np.array([m.p_flip]),
            gain=np.array([m.gain]),
            h1_share=np.array([m.h1_share]),
        ),
        market=0,
        coefficients=np.array([[coefficient]]),
        residual_scale=np.array([residual]),
        residual_df=np.array([df]),
        sessions=np.array(SESSIONS, dtype=np.float64),
        record=np.array([[RECORD]]),
        has_entry=np.array([[True]]),
        record_weight=np.array([weight]),
        relative=np.array([relative]),
    )


def judged(
    direction: ChannelDirection,
    confidence: Confidence,
    timing: ChannelTiming | None = None,
) -> ChannelModifier:
    return channel_modifier(
        ChannelJudgement(
            version_id="v",
            channel=Channel.OIL,
            reach=ChannelReach.YES,
            direction=direction,
            strength=ChannelStrength.TYPICAL,
            timing=timing,
            confidence=confidence,
            rationale="A planted judgement.",
        )
    )


def run(model: FactorModel) -> FactorOutcome:
    return simulate_factor(model, Streams(SEED), RUNS)


def test_channel_moves_turn_into_channel_units_and_bands_into_hundredths() -> None:
    outcome = run(tiny())
    expected = np.array(MOVE) * np.array(SWING)
    assert np.array_equal(outcome.channels[:, 0, :], np.broadcast_to(expected, (RUNS, 3)))
    assert np.allclose(outcome.targets[:, 0, :], expected, rtol=0.0, atol=1e-9)
    move = world_moves(outcome.targets)[0]
    for band, value in zip((move.h1, move.h5, move.h20), expected, strict=True):
        assert band.p50[0] == pytest.approx(100 * value, abs=1e-6)
    assert band_unit(Channel.RATES) == "basis_points"
    assert band_unit(Channel.OIL) == band_unit(None) == "percent"


def test_the_daily_residual_scales_with_the_square_root_of_the_horizon() -> None:
    scale = 0.01
    outcome = run(tiny(coefficient=0.0, residual=scale, df=1e6))
    for h, sessions in enumerate(SESSIONS):
        sd = float(np.std(outcome.targets[:, 0, h]))
        assert sd == pytest.approx(scale * math.sqrt(sessions), rel=0.01)


@pytest.mark.parametrize(
    ("direction", "confidence", "share"),
    [
        (ChannelDirection.OPPOSITE, Confidence.HIGH, 0.94),
        (ChannelDirection.UNCLEAR, Confidence.HIGH, 0.5),
        (ChannelDirection.UNCLEAR, Confidence.MEDIUM, 0.5 * 0.75),
        (ChannelDirection.SAME_AS_HISTORY, Confidence.HIGH, 0.0),
    ],
)
def test_flips_follow_the_direction_and_confidence(
    direction: ChannelDirection, confidence: Confidence, share: float
) -> None:
    outcome = run(tiny(judged(direction, confidence)))
    flipped = outcome.channels[:, 0, 1] < 0.0
    assert float(flipped.mean()) == pytest.approx(share, abs=0.002)


def test_h1_share_scales_the_first_session_only() -> None:
    outcome = run(
        tiny(judged(ChannelDirection.SAME_AS_HISTORY, Confidence.HIGH, ChannelTiming.GRADUAL))
    )
    expected = np.array(MOVE) * np.array(SWING)
    assert np.allclose(outcome.channels[:, 0, 0], 0.25 * expected[0], rtol=1e-12, atol=0.0)
    assert np.allclose(outcome.channels[:, 0, 1:], expected[1:], rtol=1e-12, atol=0.0)


def test_a_ring_zero_record_has_no_market_part_and_a_relative_one_does() -> None:
    plain = run(tiny(weight=1.0))
    assert plain.on_record.all()
    assert np.array_equal(plain.targets[:, 0, :], np.broadcast_to(np.array(RECORD), (RUNS, 3)))
    relative = run(tiny(weight=1.0, relative=True))
    assert np.array_equal(
        relative.targets[:, 0, :], np.array(RECORD) + relative.market_part[:, 0, :]
    )
