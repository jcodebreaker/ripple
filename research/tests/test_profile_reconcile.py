from datetime import UTC, date, datetime

import pytest

from ripple_contracts.enums import (
    Calendar,
    ClaimUnit,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    FactBasis,
    GraphOp,
    LagClass,
    ReviewStatus,
    SlotKind,
    SourceTier,
)
from ripple_contracts.models import PIPELINE_VERSION, Edge
from ripple_contracts.profile import ProfileFact, fact_id
from ripple_research.profile.reconcile import (
    Signal,
    closed,
    dropped,
    reconcile_fact,
    weakened,
)

NOW = datetime(2027, 3, 1, tzinfo=UTC)
FILED = date(2027, 2, 12)


def fact(value: float | None, period: str = "FY2026", customer: str = "msft") -> ProfileFact:
    return ProfileFact(
        fact_id=fact_id("anet", SlotKind.PROFILE_COUNTERPARTY, "customer", customer),
        entity_id="anet",
        kind=SlotKind.PROFILE_COUNTERPARTY,
        key="customer",
        object_name=customer,
        object_entity_id=customer,
        value=value,
        unit=ClaimUnit.FRACTION if value is not None else ClaimUnit.TEXT,
        period=period,
        basis=FactBasis.DISCLOSED,
        confidence=0.9,
        evidence_ids=["clm_1"],
        valid_from=FILED,
        recorded_at=NOW,
        pipeline_version=PIPELINE_VERSION,
    )


def edge(mean: float, basis: ExposureBasis, period: str = "FY2025", p: float = 0.98) -> Edge:
    return Edge(
        edge_id="msft>anet:supplier",
        src_id="msft",
        dst_id="anet",
        type=EdgeType.SUPPLIER,
        exposure_kind=ExposureKind.REV_SHARE,
        exposure_basis=basis,
        exposure_mean=mean,
        exposure_n_eff=20.0,
        p_exists=p,
        sign_prior=0.95,
        lag_class=LagClass.IMMEDIATE,
        period=period,
        confidence=0.8,
        tier=SourceTier.FILING,
        inferred=basis == ExposureBasis.CLASS_PRIOR,
        valid_from=date(2025, 1, 1),
        recorded_at=datetime(2026, 12, 4, tzinfo=UTC),
        pipeline_version=PIPELINE_VERSION,
    )


def signal(found: ProfileFact, amendment: bool = False) -> Signal:
    return Signal(found, FILED, amendment, Calendar.US)


DISCLOSED = ExposureBasis.DISCLOSED
PRIOR = ExposureBasis.CLASS_PRIOR


@pytest.mark.parametrize(
    ("found", "current", "amendment", "op", "rule", "mean", "status"),
    [
        (fact(0.26), None, False, GraphOp.CREATED, "R1", 0.26, ReviewStatus.AUTO),
        (fact(0.26), edge(0.2, DISCLOSED), False, GraphOp.VALUE_UPDATED, "R2", 0.26, "auto"),
        (fact(0.26, "FY2025"), edge(0.05, PRIOR), False, GraphOp.VALUE_UPDATED, "R2", 0.26, "auto"),
        (
            fact(0.2, "FY2025"),
            edge(0.2, DISCLOSED, p=0.6),
            False,
            GraphOp.EXISTENCE_RAISED,
            "R3",
            0.2,
            "auto",
        ),
        (fact(0.3, "FY2025"), edge(0.2, DISCLOSED), True, GraphOp.RESTATED, "R4", 0.3, "auto"),
        (
            fact(0.3, "FY2025"),
            edge(0.2, DISCLOSED),
            False,
            GraphOp.DISPUTED,
            "R7",
            0.25,
            "disputed",
        ),
    ],
)
def test_fact_changes_map_to_edge_versions(
    found: ProfileFact,
    current: Edge | None,
    amendment: bool,
    op: GraphOp,
    rule: str,
    mean: float,
    status: str,
) -> None:
    action = reconcile_fact(signal(found, amendment), current, NOW)
    assert action is not None
    assert (action.op, action.rule_id, action.edge.review_status) == (op, rule, status)
    assert action.edge.exposure_mean == pytest.approx(mean)
    assert action.edge.recorded_at == NOW
    if op == GraphOp.DISPUTED:
        assert action.review is not None
        assert current is not None
        assert action.edge.exposure_n_eff == pytest.approx(current.exposure_n_eff / 2)
        assert reconcile_fact(signal(found), action.edge, NOW) is None
    if op in (GraphOp.CREATED, GraphOp.VALUE_UPDATED):
        assert action.edge.exposure_basis == DISCLOSED
        assert not action.edge.inferred


def test_nothing_moves_without_new_evidence() -> None:
    known = edge(0.2, DISCLOSED).model_copy(update={"confidence": 0.95})
    assert reconcile_fact(signal(fact(0.2, "FY2025")), known, NOW) is None
    assert reconcile_fact(signal(fact(0.21, "FY2025")), known, NOW) is None
    assert reconcile_fact(signal(fact(0.2, "FY2024")), edge(0.3, DISCLOSED), NOW) is None
    curated = fact(0.26).model_copy(update={"basis": FactBasis.CURATED, "evidence_ids": []})
    assert reconcile_fact(signal(curated), None, NOW) is None
    assert reconcile_fact(signal(curated), edge(0.05, PRIOR), NOW) is None


def test_stated_ending_closes_and_keeps_history() -> None:
    current = edge(0.2, DISCLOSED)
    action = closed(current, FILED, "0001596532-27-000010", NOW)
    assert action is not None
    assert action.op == GraphOp.CLOSED
    assert (action.edge.valid_from, action.edge.valid_to) == (current.valid_from, FILED)
    assert closed(current, date(2024, 1, 1), "older", NOW) is None


def test_dropped_from_two_annual_lists_halves_but_never_closes() -> None:
    history = [
        fact(0.12, "FY2023", "msft"),
        fact(0.15, "FY2023", "meta"),
        fact(0.16, "FY2024", "meta"),
        fact(0.18, "FY2025", "meta"),
    ]
    assert dropped(history) == {"msft": "FY2024"}
    assert dropped(history[:3]) == {}
    gap = [fact(0.12, "FY2022", "msft"), fact(0.15, "FY2022", "meta"), *history[2:]]
    assert dropped(gap) == {}
    action = weakened(edge(0.2, DISCLOSED, p=0.98), "FY2024", NOW)
    assert action is not None
    assert action.op == GraphOp.WEAKENED
    assert action.edge.exposure_mean == pytest.approx(0.1)
    assert action.edge.p_exists == 0.98
    assert action.edge.valid_to is None
    assert weakened(action.edge, "FY2024", NOW) is None
