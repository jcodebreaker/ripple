from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from ripple_contracts.models import Edge
from ripple_data.killtest.dataset import Observed
from ripple_data.killtest.evaluate import (
    VERDICT_MODELS,
    compare,
    development,
    rivals_of,
    score_day,
    summarise,
)
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.graph import Graph, build_graph
from ripple_data.killtest.models import (
    BoolArray,
    Comparison,
    DayObs,
    DayScore,
    Evaluation,
    Fit,
    Options,
)
from ripple_data.killtest.placebo import run_placebo
from ripple_data.killtest.scenario import predict
from ripple_data.killtest.table import param_table

type EdgesAsOf = Callable[[date], list[Edge]]


@dataclass(frozen=True)
class Variant:
    options: Options = field(default_factory=Options)
    names: Callable[[DayObs], BoolArray] | None = None
    days: Callable[[DayObs], bool] | None = None


VARIANTS: dict[str, Variant] = {
    "first_hop_only": Variant(Options(hops=1)),
    "suppliers_only": Variant(Options(types=("supplier",))),
    "customers_only": Variant(Options(types=("customer",))),
    "rivals_only": Variant(Options(types=("rival",))),
    "theme_off": Variant(Options(theme=False)),
    "other_hubs_removed": Variant(names=lambda d: ~d.hub_name),
    "asian_names_excluded": Variant(names=lambda d: ~d.asian),
    "alpha_1": Variant(Options(alpha=1.0)),
    "excluding_hub_earnings_days": Variant(days=lambda d: not d.hub_day.earnings),
}


@dataclass
class GraphSource:
    ids: list[str]
    current: list[Edge]
    as_of: EdgesAsOf | None = None
    cache: dict[tuple[float, date | None], Graph] = field(default_factory=dict)
    links: dict[date, list[Edge]] = field(default_factory=dict)

    def edges(self, day: date | None = None) -> list[Edge]:
        if day is None or self.as_of is None:
            return self.current
        if day not in self.links:
            self.links[day] = self.as_of(day)
        return self.links[day]

    def graph(self, alpha: float, day: date | None = None) -> Graph:
        moment = day if self.as_of is not None else None
        key = (alpha, moment)
        if key not in self.cache:
            self.cache[key] = build_graph(self.ids, self.edges(moment), alpha)
        return self.cache[key]


@dataclass(frozen=True)
class VariantResult:
    evaluation: Evaluation
    comparisons: dict[str, Comparison]


@dataclass(frozen=True)
class Block:
    name: str
    candidates: int
    thin: int
    long_gaps: int
    evaluation: Evaluation
    comparisons: dict[str, Comparison]
    variants: dict[str, VariantResult]
    checkpoints: dict[int, dict[str, Comparison]] = field(default_factory=dict)


def _filtered(days: list[DayObs], variant: Variant) -> list[DayObs]:
    if variant.names is None:
        return days
    chooser = variant.names
    return [d.subset(chooser(d)) for d in days]


def _result(scores: list[DayScore]) -> VariantResult:
    evaluation = summarise(scores)
    return VariantResult(evaluation, {m: compare(evaluation, m, None) for m in VERDICT_MODELS})


def development_variant(days: list[DayObs], source: GraphSource, variant: Variant) -> VariantResult:
    chosen = _filtered(days, variant)
    graph = source.graph(variant.options.alpha)
    wanted = [variant.days(d) for d in chosen] if variant.days is not None else None
    return _result(development(chosen, graph, source.edges(), variant.options, wanted))


def frozen_scores(
    days: list[DayObs], source: GraphSource, fit: Fit, options: Options
) -> list[DayScore]:
    found = []
    table = param_table(fit)
    for day in days:
        graph = source.graph(options.alpha, day.hub_day.day)
        predicted = predict(day, graph.ids, source.edges(day.hub_day.day), table, options)
        found.append(score_day(day, predicted, rivals_of(day, graph)))
    return found


def frozen_variant(
    development_days: list[DayObs], days: list[DayObs], source: GraphSource, variant: Variant
) -> VariantResult:
    graph = source.graph(variant.options.alpha)
    fit = fit_all(_filtered(development_days, variant), graph, variant.options)
    chosen = _filtered(days, variant)
    if variant.days is not None:
        chosen = [d for d in chosen if variant.days(d)]
    return _result(frozen_scores(chosen, source, fit, variant.options))


def development_block(
    observed: Observed,
    source: GraphSource,
    mappings: list[dict[str, str]],
    options: Options | None = None,
) -> Block:
    chosen = options or Options()
    graph, edges = source.graph(chosen.alpha), source.edges()
    evaluation = summarise(development(observed.days, graph, edges, chosen))
    every_day = [edges] * len(observed.days)
    placebo = run_placebo(observed.days, graph, every_day, chosen, None, mappings)
    return Block(
        name="development",
        candidates=len(observed.days) + observed.thin,
        thin=observed.thin,
        long_gaps=observed.long_gaps,
        evaluation=evaluation,
        comparisons={m: compare(evaluation, m, placebo[m]) for m in VERDICT_MODELS},
        variants={k: development_variant(observed.days, source, v) for k, v in VARIANTS.items()},
    )


def frozen_block(
    name: str,
    observed: Observed,
    development_days: list[DayObs],
    source: GraphSource,
    mappings: list[dict[str, str]],
) -> Block:
    options = Options()
    graph = source.graph(options.alpha)
    fit = fit_all(development_days, graph, options)
    evaluation = summarise(frozen_scores(observed.days, source, fit, options))
    edges = [source.edges(d.hub_day.day) for d in observed.days]
    placebo = run_placebo(observed.days, graph, edges, options, fit, mappings)
    return Block(
        name=name,
        candidates=len(observed.days) + observed.thin,
        thin=observed.thin,
        long_gaps=observed.long_gaps,
        evaluation=evaluation,
        comparisons={m: compare(evaluation, m, placebo[m]) for m in VERDICT_MODELS},
        variants={
            k: frozen_variant(development_days, observed.days, source, v)
            for k, v in VARIANTS.items()
        },
    )
