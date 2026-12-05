import math

import numpy as np
from scipy.stats import rankdata

from ripple_data.killtest.models import BoolArray, FloatArray

TOP_K = 10
TIE_TOLERANCE = 1e-12


def spearman(prediction: FloatArray, realised: FloatArray) -> float:
    if prediction.size < 2:
        return 0.0
    a = rankdata(prediction)
    b = rankdata(realised)
    a = a - a.mean()
    b = b - b.mean()
    denominator = math.sqrt(float(np.dot(a, a)) * float(np.dot(b, b)))
    if denominator == 0:
        return 0.0
    return float(np.dot(a, b)) / denominator


def discounts(size: int, k: int = TOP_K) -> FloatArray:
    positions = np.arange(1, size + 1, dtype=np.float64)
    return np.where(positions <= k, 1.0 / np.log2(positions + 1.0), 0.0)


def tie_discounts(prediction: FloatArray, k: int = TOP_K) -> FloatArray:
    magnitude = np.abs(prediction)
    order = np.argsort(-magnitude, kind="stable")
    plain = discounts(prediction.size, k)
    shared = np.empty(prediction.size, dtype=np.float64)
    start = 0
    while start < order.size:
        end = start + 1
        while end < order.size and magnitude[order[start]] - magnitude[order[end]] <= TIE_TOLERANCE:
            end += 1
        shared[order[start:end]] = plain[start:end].mean()
        start = end
    return shared


def ndcg(prediction: FloatArray, realised: FloatArray, k: int = TOP_K) -> float:
    gains = np.abs(realised)
    ideal = float(np.dot(np.sort(gains)[::-1], discounts(gains.size, k)))
    if ideal == 0:
        return 0.0
    return float(np.dot(gains, tie_discounts(prediction, k))) / ideal


def direction_hits(
    prediction: FloatArray, realised: FloatArray, include: BoolArray, k: int = TOP_K
) -> tuple[int, int]:
    top = np.argsort(-np.abs(prediction), kind="stable")[:k]
    picked = [int(i) for i in top if include[i]]
    hits = sum(
        1 for i in picked if prediction[i] != 0 and np.sign(prediction[i]) == np.sign(realised[i])
    )
    return hits, len(picked)
