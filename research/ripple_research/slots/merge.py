from collections.abc import Iterable, Sequence

from ripple_contracts.dists import Bernoulli, BernoulliParams, Beta, BetaParams, Point
from ripple_contracts.enums import DistKind, PolicySource, SeverityBucket, SlotKind, VerifierResult
from ripple_contracts.evidence import confidence, n_eff_for
from ripple_contracts.models import Evidence, ModelParam, PolicyRow, PolicyTable, Slot
from ripple_research.schemas import PolicyProposal
from ripple_research.text.numbers import claimed_year

CONFLICT_SPREAD = 0.05
MEAN_DIGITS = 6
PRICED_IN_MEAN = 0.30
PRICED_IN_N_EFF = 10.0
POLICY_CONFIDENCE = 0.5
POLICY_SUM_TOLERANCE = 0.01
DEFAULT_LAMBDA = 0.5
MAX_TEXT_CHARS = 500
BUCKETS = (SeverityBucket.MILD, SeverityBucket.MODERATE, SeverityBucket.SEVERE)
VERIFIED = frozenset({VerifierResult.EXACT, VerifierResult.PARTIAL})


def evidence_pool(old: Iterable[Evidence], new: Iterable[Evidence]) -> list[Evidence]:
    pool: dict[str, Evidence] = {}
    for item in [*old, *new]:
        pool.setdefault(item.evidence_id, item)
    return [pool[key] for key in sorted(pool)]


def period_key(item: Evidence) -> int | None:
    return claimed_year(item.claim.period)


def exposure_items(pool: Iterable[Evidence]) -> list[Evidence]:
    return [
        e
        for e in pool
        if e.claim.slot_kind == SlotKind.EDGE_EXPOSURE
        and e.claim.verifier_result == VerifierResult.EXACT
        and e.claim.value is not None
        and period_key(e) is not None
    ]


def _rank(item: Evidence) -> tuple[float, int, int, float, str]:
    claim = item.claim
    return (item.score, claim.span_start, claim.span_end, claim.value or 0.0, item.evidence_id)


def collapse_by_origin(items: Iterable[Evidence]) -> list[Evidence]:
    best: dict[str, Evidence] = {}
    for item in items:
        current = best.get(item.origin_key)
        if current is None or _rank(item) > _rank(current):
            best[item.origin_key] = item
    return [best[key] for key in sorted(best)]


def latest_period(pool: Iterable[Evidence]) -> list[Evidence]:
    items = exposure_items(pool)
    years = [year for e in items if (year := period_key(e)) is not None]
    if not years:
        return []
    latest = max(years)
    return collapse_by_origin(e for e in items if period_key(e) == latest)


def best_exposure(pool: Iterable[Evidence]) -> Evidence | None:
    items = latest_period(pool)
    return max(items, key=_rank) if items else None


def _values(items: Sequence[Evidence]) -> list[tuple[float, float]]:
    return [(e.claim.value, e.score) for e in items if e.claim.value is not None]


def merge_exposure(slot: Slot, pool: Sequence[Evidence], new: Sequence[Evidence]) -> Slot | None:
    if not exposure_items(new):
        return None
    values = _values(latest_period(pool))
    weight = sum(score for _, score in values)
    raw = sum(v * s for v, s in values) / weight if weight > 0 else values[0][0]
    level = confidence(latest_period(pool))
    n_eff = n_eff_for(level)
    if max(v for v, _ in values) - min(v for v, _ in values) > CONFLICT_SPREAD:
        n_eff /= 2.0
    return slot.model_copy(
        update={
            "dist": Beta(
                kind=DistKind.BETA, params=BetaParams(mean=round(raw, MEAN_DIGITS), n_eff=n_eff)
            ),
            "confidence": level,
            "n_eff": n_eff,
            "evidence_ids": [e.evidence_id for e in pool],
        }
    )


def merge_exists(slot: Slot, pool: Sequence[Evidence], new: Sequence[Evidence]) -> Slot | None:
    if not new:
        return None
    level = confidence(e for e in pool if e.claim.verifier_result in VERIFIED)
    prior = slot.dist.params.p if isinstance(slot.dist, Bernoulli) else 0.0
    return slot.model_copy(
        update={
            "dist": Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=max(prior, level))),
            "confidence": level,
            "evidence_ids": [e.evidence_id for e in pool],
        }
    )


def merge_priced_in(slot: Slot, new: Sequence[Evidence]) -> Slot | None:
    texts = [e for e in new if e.claim.unit == "text"]
    if not texts:
        return None
    return slot.model_copy(
        update={
            "dist": Beta(
                kind=DistKind.BETA, params=BetaParams(mean=PRICED_IN_MEAN, n_eff=PRICED_IN_N_EFF)
            ),
            "confidence": confidence(texts),
            "n_eff": PRICED_IN_N_EFF,
            "evidence_ids": sorted({*slot.evidence_ids, *(e.evidence_id for e in texts)}),
        }
    )


def valid_proposal(proposal: PolicyProposal) -> bool:
    buckets = [r.bucket for r in proposal.rows]
    if sorted(buckets) != sorted(b.value for b in BUCKETS):
        return False
    for row in proposal.rows:
        if len(row.probs) != len(BUCKETS) or any(not 0.0 <= p <= 1.0 for p in row.probs):
            return False
        if abs(sum(row.probs) - 1.0) > POLICY_SUM_TOLERANCE:
            return False
    return True


def blend(proposed: Sequence[float], base: Sequence[float], weight: float) -> list[float]:
    mixed = [weight * p + (1.0 - weight) * b for p, b in zip(proposed, base, strict=True)]
    total = sum(mixed)
    return [m / total for m in mixed]


def merge_policy(slot: Slot, proposal: PolicyProposal, weight: float) -> Slot | None:
    if slot.policy is None or not valid_proposal(proposal):
        return None
    base = {row.bucket: row.probs for row in slot.policy.rows}
    by_bucket = {SeverityBucket(r.bucket): r for r in proposal.rows}
    rows = [
        PolicyRow(
            bucket=bucket,
            probs=blend(by_bucket[bucket].probs, base[bucket], weight),
            rationale=by_bucket[bucket].rationale[:MAX_TEXT_CHARS],
            precedent=by_bucket[bucket].precedent[:MAX_TEXT_CHARS],
        )
        for bucket in BUCKETS
    ]
    policy = PolicyTable(
        player_id=slot.policy.player_id,
        action_ids=list(slot.policy.action_ids),
        rows=rows,
        source=PolicySource.BLEND,
        blend_lambda=weight,
    )
    return slot.model_copy(
        update={"policy": policy, "confidence": max(slot.confidence, POLICY_CONFIDENCE)}
    )


def lambda_policy(params: Sequence[ModelParam]) -> float:
    for param in params:
        if param.name == "lambda_policy" and isinstance(param.dist, Point):
            return param.dist.params.value
    return DEFAULT_LAMBDA
