import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime

from ripple_contracts.enums import (
    Calendar,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    FactBasis,
    GraphOp,
    LagClass,
    ReviewStatus,
    SourceTier,
)
from ripple_contracts.evidence import n_eff_for
from ripple_contracts.models import PIPELINE_VERSION, Edge
from ripple_contracts.profile import ProfileFact, is_quarter, period_order, period_year
from ripple_contracts.refs import EdgeId


@dataclass(frozen=True)
class Prior:
    kind: ExposureKind
    mean: float
    n_eff: float
    p_exists: float
    sign: float


AGREEMENT_PRIORS: dict[str, Prior] = {
    EdgeType.SUPPLIER: Prior(ExposureKind.REV_SHARE, 0.05, 2.0, 0.9, 0.95),
    EdgeType.CUSTOMER: Prior(ExposureKind.COGS_SHARE, 0.10, 2.0, 0.9, 0.85),
}

DISCLOSED_P_EXISTS = 0.98
SUPPLIER_SIGN_PRIOR = 0.95
WEAKEN_FACTOR = 0.5
DISPUTE_ABS = 0.05
DISPUTE_REL = 0.20
SAME_VALUE = 1e-6
DROPPED_MARK = "no longer named"
QUARTER_DECREASE = "a later quarter states a smaller share, which weakens the link"
COMPARED_EXCLUDED = frozenset({"recorded_at"})
PROFILE_RULE = re.compile(r"^R[1-8] ")
AUTO_OPS = frozenset(
    {GraphOp.CREATED, GraphOp.VALUE_UPDATED, GraphOp.EXISTENCE_RAISED, GraphOp.RESTATED}
)


@dataclass(frozen=True)
class Signal:
    fact: ProfileFact
    document_date: date
    amendment: bool
    calendar: Calendar


@dataclass(frozen=True)
class Action:
    edge: Edge
    op: GraphOp
    rule_id: str
    previous: Edge | None
    fact_ids: tuple[str, ...]
    note: str
    review: str | None = None


def customer_edge_id(owner_id: str, customer_id: str) -> str:
    return str(EdgeId(customer_id, owner_id, EdgeType.SUPPLIER))


def _basis(fact: ProfileFact) -> ExposureBasis:
    return ExposureBasis.DERIVED if fact.basis == FactBasis.DERIVED else ExposureBasis.DISCLOSED


def _rule(base: str, fact: ProfileFact) -> str:
    rolled = fact.derivation is not None and "subsidiary" in fact.derivation
    return f"{base}+R8" if rolled else base


def _note(fact: ProfileFact, text: str) -> str:
    return f"{text} ({fact.fact_id}{'; ' + fact.derivation if fact.derivation else ''})"


def _sized(signal: Signal, value: float, now: datetime) -> dict[str, object]:
    fact = signal.fact
    return {
        "exposure_mean": value,
        "exposure_basis": _basis(fact),
        "exposure_n_eff": n_eff_for(fact.confidence),
        "inferred": False,
        "period": fact.period or str(signal.document_date.year),
        "confidence": fact.confidence,
        "tier": SourceTier.FILING,
        "evidence_ids": list(fact.evidence_ids),
        "recorded_at": now,
        "pipeline_version": PIPELINE_VERSION,
    }


def verified(fact: ProfileFact) -> bool:
    return fact.basis != FactBasis.CURATED and bool(fact.evidence_ids)


def created(signal: Signal, now: datetime) -> Action | None:
    fact = signal.fact
    if fact.value is None or fact.object_entity_id is None or not verified(fact):
        return None
    edge = Edge.model_validate(
        {
            "edge_id": customer_edge_id(fact.entity_id, fact.object_entity_id),
            "src_id": fact.object_entity_id,
            "dst_id": fact.entity_id,
            "type": EdgeType.SUPPLIER,
            "exposure_kind": ExposureKind.REV_SHARE,
            "p_exists": DISCLOSED_P_EXISTS,
            "sign_prior": SUPPLIER_SIGN_PRIOR,
            "lag_class": LagClass.IMMEDIATE
            if signal.calendar == Calendar.US
            else LagClass.NEXT_SESSION,
            "derivation": _note(fact, "R1 created from a verified disclosed share"),
            "valid_from": signal.document_date,
            **_sized(signal, fact.value, now),
        }
    )
    return Action(
        edge, GraphOp.CREATED, _rule("R1", fact), None, (fact.fact_id,), edge.derivation or ""
    )


def _changed(current: Edge, update: dict[str, object]) -> Edge | None:
    candidate = Edge.model_validate({**current.model_dump(), **update})
    left = current.model_dump(exclude=set(COMPARED_EXCLUDED))
    right = candidate.model_dump(exclude=set(COMPARED_EXCLUDED))
    return None if left == right else candidate


def _action(
    current: Edge, update: dict[str, object], op: GraphOp, rule: str, fact: ProfileFact
) -> Action | None:
    edge = _changed(current, update)
    if edge is None:
        return None
    review = "equal-tier sources disagree on the size" if op == GraphOp.DISPUTED else None
    return Action(
        edge, op, rule, current, (fact.fact_id,), str(update.get("derivation", "")), review
    )


def strengthened(signal: Signal, current: Edge, now: datetime) -> Action | None:
    fact = signal.fact
    value = fact.value
    if value is None or not verified(fact):
        return None
    update = {
        **_sized(signal, value, now),
        "p_exists": max(current.p_exists, DISCLOSED_P_EXISTS),
        "valid_from": signal.document_date,
        "valid_to": None,
        "review_status": ReviewStatus.AUTO,
        "derivation": _note(fact, f"R2 verified share replaced {current.exposure_basis.value}"),
    }
    return _action(current, update, GraphOp.VALUE_UPDATED, _rule("R2", fact), fact)


def confirmed(signal: Signal, current: Edge, now: datetime) -> Action | None:
    fact = signal.fact
    update: dict[str, object] = {
        "p_exists": max(current.p_exists, fact.confidence),
        "confidence": max(current.confidence, fact.confidence),
        "recorded_at": now,
        "evidence_ids": sorted({*current.evidence_ids, *fact.evidence_ids}),
    }
    if update["p_exists"] == current.p_exists and update["confidence"] == current.confidence:
        return None
    update["derivation"] = _note(fact, "R3 named again in a newer filing")
    return _action(current, update, GraphOp.EXISTENCE_RAISED, _rule("R3", fact), fact)


def _material(left: float, right: float) -> bool:
    gap = abs(left - right)
    return gap > DISPUTE_ABS or gap > DISPUTE_REL * max(abs(left), abs(right))


def same_period(signal: Signal, current: Edge, now: datetime) -> Action | None:
    fact = signal.fact
    value = fact.value
    if value is None:
        return None
    if current.review_status == ReviewStatus.DISPUTED:
        return None
    if abs(value - current.exposure_mean) <= SAME_VALUE:
        return confirmed(signal, current, now)
    if signal.amendment:
        update = {
            **_sized(signal, value, now),
            "derivation": _note(fact, "R4 restated by an amendment"),
        }
        return _action(current, update, GraphOp.RESTATED, _rule("R4", fact), fact)
    if not _material(value, current.exposure_mean):
        return confirmed(signal, current, now)
    update = {
        "exposure_mean": (value + current.exposure_mean) / 2.0,
        "exposure_n_eff": current.exposure_n_eff / 2.0,
        "review_status": ReviewStatus.DISPUTED,
        "evidence_ids": sorted({*current.evidence_ids, *fact.evidence_ids}),
        "recorded_at": now,
        "derivation": _note(fact, f"R7 dispute: {current.exposure_mean:g} against {value:g}"),
    }
    return _action(current, update, GraphOp.DISPUTED, _rule("R7", fact), fact)


def reconcile_fact(signal: Signal, current: Edge | None, now: datetime) -> Action | None:
    if current is None:
        return created(signal, now)
    if signal.fact.value is None:
        return confirmed(signal, current, now)
    if current.exposure_basis == ExposureBasis.CLASS_PRIOR:
        return strengthened(signal, current, now)
    new, old = period_order(signal.fact.period), period_order(current.period)
    if is_quarter(signal.fact.period) and not is_quarter(current.period):
        return confirmed(signal, current, now)
    if new is None or old is None or new > old:
        action = strengthened(signal, current, now)
        both = is_quarter(signal.fact.period) and is_quarter(current.period)
        lower = signal.fact.value < current.exposure_mean - SAME_VALUE
        return replace(action, review=QUARTER_DECREASE) if action and both and lower else action
    if new == old:
        return same_period(signal, current, now)
    return None


def agreed(signal: Signal, edge_id: EdgeId, now: datetime) -> Action | None:
    fact = signal.fact
    if fact.object_entity_id is None or not verified(fact):
        return None
    prior = AGREEMENT_PRIORS[edge_id.type]
    edge = Edge(
        edge_id=str(edge_id),
        src_id=edge_id.src_id,
        dst_id=edge_id.dst_id,
        type=edge_id.type,
        exposure_kind=prior.kind,
        exposure_basis=ExposureBasis.CLASS_PRIOR,
        exposure_mean=prior.mean,
        exposure_n_eff=prior.n_eff,
        p_exists=max(prior.p_exists, fact.confidence),
        sign_prior=prior.sign,
        lag_class=LagClass.DRIFT,
        period=fact.period or f"{signal.document_date:%Y-%m}",
        confidence=fact.confidence,
        tier=SourceTier.INFERENCE,
        inferred=True,
        derivation=_note(fact, "R1 created from a material agreement in a current report"),
        valid_from=signal.document_date,
        recorded_at=now,
        pipeline_version=PIPELINE_VERSION,
        evidence_ids=list(fact.evidence_ids),
    )
    return Action(
        edge, GraphOp.CREATED, _rule("R1", fact), None, (fact.fact_id,), edge.derivation or ""
    )


def closed(current: Edge, document_date: date, trigger: str, now: datetime) -> Action | None:
    if current.valid_to is not None or document_date <= current.valid_from:
        return None
    update: dict[str, object] = {
        "valid_to": document_date,
        "recorded_at": now,
        "derivation": f"R6 closed: a stated ending in {trigger}",
    }
    edge = Edge.model_validate({**current.model_dump(), **update})
    return Action(edge, GraphOp.CLOSED, "R6", current, (), str(update["derivation"]))


def dropped(history: Sequence[ProfileFact]) -> dict[str, str]:
    named: dict[str, set[str]] = {}
    for fact in history:
        if fact.object_entity_id is not None and fact.period is not None:
            named.setdefault(fact.period, set()).add(fact.object_entity_id)
    periods = sorted(named, key=lambda p: period_year(p) or 0, reverse=True)
    years = [period_year(p) or 0 for p in periods[:3]]
    if len(years) < 3 or years != [years[0], years[0] - 1, years[0] - 2]:
        return {}
    recent = named[periods[0]] | named[periods[1]]
    earlier = set().union(*(named[p] for p in periods[2:]))
    return dict.fromkeys(sorted(earlier - recent), periods[1])


def weakened(current: Edge, since: str, now: datetime) -> Action | None:
    if current.derivation is not None and DROPPED_MARK in current.derivation:
        return None
    note = f"R5 weakened: {DROPPED_MARK} in the two annual filings since {since}"
    update: dict[str, object] = {
        "exposure_mean": current.exposure_mean * WEAKEN_FACTOR,
        "recorded_at": now,
        "derivation": note,
    }
    edge = Edge.model_validate({**current.model_dump(), **update})
    return Action(edge, GraphOp.WEAKENED, "R5", current, (), note)
