import itertools
import math

import numpy as np
import pytest

from ripple_data.killtest.metrics import direction_hits, ndcg, spearman, tie_discounts
from ripple_data.killtest.models import FloatArray


def test_spearman_hand_cases() -> None:
    a = np.array([1.0, 2.0, 3.0, 4.0])
    assert spearman(a, a) == pytest.approx(1.0)
    assert spearman(a, -a) == pytest.approx(-1.0)
    assert spearman(np.zeros(4), a) == 0.0
    assert spearman(np.array([1.0]), np.array([2.0])) == 0.0
    tied = spearman(np.array([0.0, 0.0, 1.0]), np.array([1.0, 2.0, 3.0]))
    assert tied == pytest.approx(math.sqrt(3) / 2)


def _plain_ndcg(order: tuple[int, ...], realised: FloatArray) -> float:
    gains = np.abs(realised)
    disc = 1 / np.log2(np.arange(2, len(order) + 2))
    disc[10:] = 0
    return float(gains[list(order)] @ disc) / float(np.sort(gains)[::-1] @ disc)


def test_ndcg_hand_cases_and_tie_averaging() -> None:
    realised = np.array([3.0, 2.0, 1.0])
    assert ndcg(realised, realised) == pytest.approx(1.0)
    expected = (1 + 2 / math.log2(3) + 3 / 2) / (3 + 2 / math.log2(3) + 1 / 2)
    assert ndcg(np.array([1.0, 2.0, 3.0]), realised) == pytest.approx(expected)
    assert ndcg(realised, np.zeros(3)) == 0.0
    shared = (1 + 1 / math.log2(3)) / 2
    tied = (3 * shared + 1 * shared + 2 * 0.5) / (3 + 2 / math.log2(3) + 0.5)
    assert ndcg(np.array([1.0, 1.0, 0.0]), np.array([3.0, 1.0, 2.0])) == pytest.approx(tied)
    y = np.array([4.0, -1.0, 2.5, 0.5])
    prediction = np.array([0.0, 2.0, 0.0, 0.0])
    orders = [o for o in itertools.permutations(range(4)) if o[0] == 1]
    average = np.mean([_plain_ndcg(o, y) for o in orders])
    assert ndcg(prediction, y) == pytest.approx(average)
    assert ndcg(np.zeros(4), y) == pytest.approx(
        np.mean([_plain_ndcg(o, y) for o in itertools.permutations(range(4))])
    )
    many = tie_discounts(np.zeros(12))
    assert many == pytest.approx(np.full(12, sum(1 / math.log2(k + 1) for k in range(1, 11)) / 12))


def test_direction_hits_count_zero_predictions_as_misses() -> None:
    prediction = np.array([2.0, -1.0, 0.0, 3.0])
    realised = np.array([1.0, 1.0, 5.0, 2.0])
    include = np.array([True, True, True, False])
    assert direction_hits(prediction, realised, include) == (1, 3)
