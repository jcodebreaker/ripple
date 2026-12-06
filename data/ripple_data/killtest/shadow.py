from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from ripple_contracts.models import Edge
from ripple_data.killtest.dataset import Candidate, HubDayBuilder
from ripple_data.killtest.fitting import phi_for
from ripple_data.killtest.graph import Graph
from ripple_data.killtest.metrics import ndcg, spearman
from ripple_data.killtest.models import SHRINK_DAYS, DayObs, Fit, FloatArray, Options
from ripple_data.killtest.scenario import predict
from ripple_data.killtest.table import param_table

BLEND_WEIGHT = 0.5
BLEND_VARIANTS = (0.25, 1.0)
B3_SHRINK_DAYS = SHRINK_DAYS
B3_GAP_DAYS = 14

type Json = dict[str, object]


def blend_key(weight: float) -> str:
    return f"C1_{weight:g}"


def zscore(values: FloatArray) -> FloatArray:
    spread = float(np.std(values))
    if values.size == 0 or spread == 0.0:
        return np.zeros_like(values)
    return np.asarray((values - values.mean()) / spread, dtype=np.float64)


def blends(b1: FloatArray, link: FloatArray) -> dict[str, FloatArray]:
    b1_z, link_z = zscore(b1), zscore(link)
    return {
        blend_key(w): np.asarray(b1_z + w * link_z, dtype=np.float64)
        for w in (BLEND_WEIGHT, *BLEND_VARIANTS)
    }


@dataclass
class PriorDays:
    builder: HubDayBuilder
    candidates: list[Candidate]
    seen: dict[tuple[str, date], DayObs] = field(default_factory=dict)

    def before(self, hub: str, day: date) -> list[DayObs]:
        cut = day - timedelta(days=B3_GAP_DAYS)
        found = []
        for score, other, when in self.candidates:
            if other != hub or when > cut:
                continue
            key = (other, when)
            if key not in self.seen:
                self.seen[key] = self.builder.observe(other, when, score)[0]
            found.append(self.seen[key])
        return found


def empirical_beta(day: DayObs, prior: Sequence[DayObs], phi: float) -> tuple[FloatArray, int]:
    num = np.zeros(len(day.names), dtype=np.float64)
    den = np.zeros(len(day.names), dtype=np.float64)
    count = np.zeros(len(day.names), dtype=np.float64)
    where = {n: i for i, n in enumerate(day.names)}
    for past in prior:
        move = past.hub_day.ar_hub
        if not np.isfinite(move) or move == 0.0:
            continue
        for name, y in zip(past.names, past.y, strict=True):
            i = where.get(name)
            if i is not None and np.isfinite(y):
                num[i] += y * move
                den[i] += move * move
                count[i] += 1.0
    slope = np.divide(num, den, out=np.zeros_like(num), where=den > 0)
    sector = day.beta_theme * phi
    shrunk = (count * slope + B3_SHRINK_DAYS * sector) / (count + B3_SHRINK_DAYS)
    return np.asarray(shrunk * day.hub_day.ar_hub, dtype=np.float64), len(prior)


def shadow_row(
    day: DayObs,
    graph: Graph,
    ids: Sequence[str],
    edges: Sequence[Edge],
    fit: Fit,
    prior: Sequence[DayObs],
) -> Json:
    b1 = predict(day, ids, edges, param_table(fit), Options())["B1"]
    link = graph.first_hop(day.hub_day.hub, day.names)["supplier"] * day.hub_day.ar_hub
    b3, prior_days = empirical_beta(day, prior, phi_for(fit, day.hub_day.hub))
    arms = {"B1": b1, **blends(b1, link), "B3": b3}
    return {
        "spearman": {k: round(spearman(v, day.y), 6) for k, v in arms.items()},
        "ndcg10": {k: round(ndcg(v, day.y), 6) for k, v in arms.items()},
        "b3_prior_days": prior_days,
    }
