from datetime import date

import numpy as np

from ripple_data.errors import DataError
from ripple_data.killtest.amendment_store import EvidenceSource, QuoteChecker, Recorder
from ripple_data.killtest.forward_runner import ForwardInputs
from ripple_data.killtest.forward_store import Json, fit_from_json
from ripple_data.killtest.models import DayObs, FloatArray, Options
from ripple_data.killtest.ranges import Centres, centres, quantiles
from ripple_data.killtest.shadow import PriorDays, shadow_row
from ripple_data.killtest.shadow_stats import LEVELS


def _sigma(inputs: ForwardInputs, day: DayObs) -> FloatArray:
    builder = inputs.builder
    return np.array([builder.sigma_at(n, day.hub_day.day) for n in day.names], dtype=np.float64)


def _levels(found: list[Centres]) -> dict[str, list[float]]:
    y = np.concatenate([c.y for c in found])
    sigma = np.concatenate([c.sigma for c in found])
    result = {}
    for key in ("model", "baseline"):
        z = (y - np.concatenate([getattr(c, key) for c in found])) / sigma
        result[key] = [float(v) for v in np.percentile(z, [100 * lv for lv in LEVELS])]
    return result


def past_quantiles(inputs: ForwardInputs, forward: Json) -> Json:
    fit = fit_from_json(forward.get("fit"))
    observed = inputs.builder.observe_all(inputs.past)
    graph = inputs.source.graph(Options().alpha)
    found = [centres(d, graph, fit, _sigma(inputs, d)) for d in observed.days]
    past = [{"hub": d.hub_day.hub, "date": d.hub_day.day.isoformat()} for d in observed.days]
    if past != forward.get("past_days"):
        raise DataError("the past days differ from the ones the v2.1 forward store froze")
    if not found:
        raise DataError("no past supplier name-days to freeze range percentiles from")
    return {
        "q80": quantiles(found),
        "levels_5": _levels(found),
        "past_name_days": int(sum(c.y.size for c in found)),
    }


def recorder(inputs: ForwardInputs, source: EvidenceSource, forward: Json) -> Recorder:
    fit = fit_from_json(forward.get("fit"))
    checker = QuoteChecker(source)
    prior = PriorDays(inputs.builder, [*inputs.past, *inputs.forward])
    scores = {c[2]: c for c in inputs.forward}

    def record(row: Json) -> Json:
        day = date.fromisoformat(str(row.get("date")))
        score, hub, _ = scores[day]
        observed = inputs.builder.observe(hub, day, score)[0]
        edges = inputs.source.edges(day)
        graph = inputs.source.graph(Options().alpha, day)
        shadow = shadow_row(observed, graph, inputs.ids, edges, fit, prior.before(hub, day))
        return {**checker.row(hub, day, edges), "shadow": shadow}

    return record
