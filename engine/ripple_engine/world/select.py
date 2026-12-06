import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from ripple_contracts.world import (
    Catalogue,
    Channel,
    ChannelJudgement,
    ChannelMove,
    ChannelPrior,
    EntityRecord,
    ExposureFactRef,
    Horizon,
    RecordRule,
    Ring,
    Scope,
    SelectionKept,
    SelectionLeftOut,
    SelectionReason,
    SelectionReport,
    Sensitivity,
    channel_modifier,
    expected_multiplier,
    record_weight,
)
from ripple_engine.errors import InvalidSpecError

SCORE_HORIZON = Horizon.H5
LEFT_OUT_SHOWN = 10


@dataclass(frozen=True)
class ScopeBudget:
    groups: int
    stocks: int
    shared: int = 0


SCOPE_BUDGETS: Mapping[Scope, ScopeBudget] = MappingProxyType(
    {
        Scope.CONTAINED: ScopeBudget(groups=0, stocks=0, shared=10),
        Scope.STANDARD: ScopeBudget(groups=10, stocks=15),
        Scope.BROAD: ScopeBudget(groups=20, stocks=30),
    }
)


@dataclass(frozen=True)
class RowScore:
    channel_score: float
    record_score: float
    record_weight: float

    @property
    def score(self) -> float:
        w = self.record_weight
        return (1.0 - w) * self.channel_score + w * self.record_score


def expected_channel_moves(
    matches: Mapping[str, float],
    moves: Sequence[ChannelMove],
    priors: Mapping[Channel, ChannelPrior],
    judgements: Sequence[ChannelJudgement],
    prior_events: float,
) -> dict[Channel, float]:
    total = math.fsum(matches.values())
    if total <= 0.0:
        raise InvalidSpecError("expected channel moves need at least one analogue event")
    keep = total / (total + prior_events)
    out: dict[Channel, float] = {}
    for judgement in judgements:
        multiplier = expected_multiplier(channel_modifier(judgement), SCORE_HORIZON)
        if multiplier == 0.0:
            continue
        prior = priors[judgement.channel]
        found = [
            (matches[m.event_id] / total, m.move.at(SCORE_HORIZON))
            for m in moves
            if m.channel is judgement.channel
        ]
        present = math.fsum(p for p, _ in found)
        history = math.fsum(p * v for p, v in found)
        base = keep * history + (1.0 - keep * present) * prior.news_mean.at(SCORE_HORIZON)
        out[judgement.channel] = multiplier * base * prior.swing.at(SCORE_HORIZON)
    return out


def row_score(
    sensitivity: Sensitivity,
    record: EntityRecord,
    matches: Mapping[str, float],
    expected: Mapping[Channel, float],
    rule: RecordRule,
) -> RowScore:
    lacking = sorted({e.event_id for e in record.entries} - set(matches))
    if lacking:
        raise InvalidSpecError(f"record entries without a match weight: {lacking}")
    swing = sensitivity.swing.at(SCORE_HORIZON)
    coefficients = sensitivity.coefficients
    channel = math.fsum(coefficients.get(c, 0.0) * move for c, move in sorted(expected.items()))
    weights = [matches[e.event_id] for e in record.entries]
    mass = math.fsum(weights)
    mean = 0.0
    if mass > 0.0:
        moves = [e.move.at(SCORE_HORIZON) for e in record.entries]
        mean = math.fsum(m * a for m, a in zip(weights, moves, strict=True)) / mass
    return RowScore(
        channel_score=abs(channel) / swing,
        record_score=abs(mean) / swing,
        record_weight=record_weight(weights, rule),
    )


def _parts(score: RowScore) -> tuple[float, float, float, float]:
    return (score.channel_score, score.record_score, score.record_weight, score.score)


def _ranked(ids: Sequence[str], rank: Mapping[str, float]) -> list[str]:
    return sorted(ids, key=lambda target_id: (-rank[target_id], target_id))


def _reasons(
    catalogue: Catalogue,
    rank: Mapping[str, float],
    budget: ScopeBudget,
    named: Sequence[str],
    facts: Sequence[ExposureFactRef],
) -> dict[str, SelectionReason]:
    reasons = {t: SelectionReason.NAMED for t in sorted(named) if t in rank}
    rows = [r for r in catalogue.rows if r.target_id in rank]
    for row in rows:
        if row.ring is Ring.MARKET:
            reasons.setdefault(row.target_id, SelectionReason.MARKET_RING)
    for ring, size in ((Ring.GROUPS, budget.groups), (Ring.STOCKS, budget.stocks)):
        open_ids = [r.target_id for r in rows if r.ring is ring and r.target_id not in reasons]
        for target_id in _ranked(open_ids, rank)[:size]:
            reasons[target_id] = SelectionReason.SCORE
    rest = [r.target_id for r in rows if r.ring is not Ring.MARKET and r.target_id not in reasons]
    for target_id in _ranked(rest, rank)[: budget.shared]:
        reasons[target_id] = SelectionReason.SCORE
    stocks = {r.target_id for r in rows if r.ring is Ring.STOCKS}
    for fact in sorted(facts, key=lambda f: (f.target_id, f.reason)):
        if fact.target_id in stocks:
            reasons.setdefault(fact.target_id, SelectionReason.RESEARCH_FACT)
    return reasons


def select_targets(
    catalogue: Catalogue,
    scores: Sequence[Mapping[str, RowScore]],
    scope: Scope,
    named: Sequence[str] = (),
    facts: Sequence[ExposureFactRef] = (),
) -> list[SelectionReport]:
    if not scores:
        raise InvalidSpecError("selection needs the scores of at least one version")
    scored = set(scores[0])
    if any(set(s) != scored for s in scores):
        raise InvalidSpecError("every version scores the same catalogue rows")
    known = {r.target_id for r in catalogue.rows}
    unknown = sorted({*named, *(f.target_id for f in facts), *scored} - known)
    if unknown:
        raise InvalidSpecError(f"not in the catalogue: {unknown}")
    numbers = [(t, s[t]) for s in scores for t in sorted(s)]
    bad = sorted({t for t, r in numbers if not all(map(math.isfinite, _parts(r)))})
    if bad:
        raise InvalidSpecError(f"scores that are not finite: {bad}")
    rank = {t: max(s[t].score for s in scores) for t in scored}
    budget = SCOPE_BUDGETS[scope]
    reasons = _reasons(catalogue, rank, budget, named, facts)
    out_ids = _ranked([t for t in scored if t not in reasons], rank)[:LEFT_OUT_SHOWN]
    return [
        SelectionReport(
            considered=len(catalogue.rows),
            budget_groups=budget.groups,
            budget_stocks=budget.stocks,
            budget_shared=budget.shared,
            kept=[
                SelectionKept(
                    target_id=t,
                    reason=reasons[t],
                    score=version[t].score,
                    channel_score=version[t].channel_score,
                    record_score=version[t].record_score,
                    record_weight=version[t].record_weight,
                )
                for t in sorted(reasons)
            ],
            left_out=[
                SelectionLeftOut(target_id=t, score=version[t].score) for t in sorted(out_ids)
            ],
        )
        for version in scores
    ]
