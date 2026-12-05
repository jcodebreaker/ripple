from datetime import UTC, date, datetime

import pytest

from ripple_contracts.dists import Bernoulli, BernoulliParams, Beta, BetaParams, Dist
from ripple_contracts.enums import (
    AgentRole,
    ClaimUnit,
    DistKind,
    PolicySource,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import Claim, Document, Evidence, Slot
from ripple_research.agents.planner import gap_slot, validate_plan
from ripple_research.roles import GAP_ROUND_CAPS, ROUND_ONE_CAPS
from ripple_research.schemas import Assignment, Plan, PolicyProposal, ProposedRow
from ripple_research.slots.merge import (
    blend,
    lambda_policy,
    merge_exists,
    merge_exposure,
    merge_policy,
    merge_priced_in,
    valid_proposal,
)
from ripple_testing import make_spec

AS_OF = date(2026, 12, 4)


def document(
    sha: str, tier: SourceTier = SourceTier.FILING, published: date | None = AS_OF
) -> Document:
    return Document(
        doc_id="doc_" + sha[:16],
        url=f"https://news.example.com/{sha}"
        if tier == SourceTier.NEWS
        else f"https://www.sec.gov/{sha}",
        title="t",
        publisher="p",
        tier=tier,
        published_at=published,
        fetched_at=datetime(2026, 12, 4, tzinfo=UTC),
        sha256=sha,
        storage_path="x",
    )


def evidence(
    sha: str,
    value: float | None = None,
    result: VerifierResult = VerifierResult.EXACT,
    published: date | None = AS_OF,
    kind: SlotKind = SlotKind.EDGE_EXPOSURE,
    unit: ClaimUnit = ClaimUnit.FRACTION,
) -> Evidence:
    claim = Claim(
        claim_id="clm_" + sha[:16],
        doc_id="doc_" + sha[:16],
        span_start=0,
        span_end=10,
        quote="q" * 30,
        slot_kind=kind,
        subject_id="msft",
        object_id="anet",
        value=value,
        unit=unit,
        period="FY2025" if value is not None else None,
        extractor_model="m",
        verifier_result=result,
        created_at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    return scored_evidence(claim, document(sha, published=published))


def slot(kind: SlotKind, dist: Dist | None, confidence: float = 0.5) -> Slot:
    return Slot(
        slot_id="edge:msft>anet:supplier:exposure",
        kind=kind,
        subject_id="anet",
        label="l",
        dist=dist,
        confidence=confidence,
        n_eff=10.0,
        status=SlotStatus.OPEN,
    )


def test_conflict_halves_n_eff() -> None:
    exposure = slot(
        SlotKind.EDGE_EXPOSURE, Beta(kind=DistKind.BETA, params=BetaParams(mean=0.1, n_eff=5))
    )
    agree = [evidence("a" * 16, 0.20), evidence("b" * 16, 0.22)]
    conflict = [evidence("a" * 16, 0.20), evidence("b" * 16, 0.30)]
    agreeing = merge_exposure(exposure, agree, agree)
    conflicting = merge_exposure(exposure, conflict, conflict)
    assert agreeing is not None
    assert conflicting is not None
    assert agreeing.dist is not None
    assert isinstance(conflicting.dist, Beta)
    assert conflicting.n_eff == pytest.approx(agreeing.n_eff / 2)
    assert conflicting.dist.params.mean == pytest.approx(0.25)
    partial = [evidence("c" * 16, None, VerifierResult.PARTIAL)]
    assert merge_exposure(exposure, partial, partial) is None


def test_exists_and_priced_in_merges() -> None:
    exists = slot(
        SlotKind.EDGE_EXISTS, Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.9)), 0.5
    )
    seen = [evidence("a" * 16, None, VerifierResult.PARTIAL)]
    merged = merge_exists(exists, seen, seen)
    assert merged is not None
    assert isinstance(merged.dist, Bernoulli)
    assert merged.dist.params.p == pytest.approx(0.9)
    assert merged.confidence == pytest.approx(0.57)
    assert merge_exists(exists, seen, []) is None
    failed = [evidence("d" * 16, None, VerifierResult.FAILED)]
    unverified = merge_exists(exists, failed, failed)
    assert unverified is not None
    assert unverified.confidence == 0.0
    priced = slot(
        SlotKind.PRICED_IN, Beta(kind=DistKind.BETA, params=BetaParams(mean=0.05, n_eff=10))
    )
    text = evidence(
        "b" * 16, None, VerifierResult.PARTIAL, kind=SlotKind.PRICED_IN, unit=ClaimUnit.TEXT
    )
    filled = merge_priced_in(priced, [text])
    assert filled is not None
    assert isinstance(filled.dist, Beta)
    assert filled.dist.params.mean == pytest.approx(0.30)
    assert merge_priced_in(priced, [evidence("c" * 16, 0.2)]) is None


def proposal(rows: list[tuple[str, list[float]]]) -> PolicyProposal:
    return PolicyProposal(
        rows=[
            ProposedRow.model_validate(
                {"bucket": b, "probs": p, "rationale": "r", "precedent": "p"}
            )
            for b, p in rows
        ]
    )


def test_policy_blend_renormalises() -> None:
    spec = make_spec()
    policy_slot = next(s for s in spec.slots if s.kind == SlotKind.PLAYER_POLICY)
    good = proposal(
        [("mild", [0.8, 0.15, 0.05]), ("moderate", [0.6, 0.3, 0.1]), ("severe", [0.4, 0.4, 0.2])]
    )
    merged = merge_policy(policy_slot, good, lambda_policy(spec.params))
    assert merged is not None
    assert merged.policy is not None
    assert merged.policy.source == PolicySource.BLEND
    for row in merged.policy.rows:
        assert sum(row.probs) == pytest.approx(1.0)
    assert merged.policy.rows[0].probs[0] == pytest.approx(0.825)
    assert blend([0.5, 0.5, 0.2], [0.85, 0.1, 0.05], 0.5) == pytest.approx(
        [0.675 / 1.1, 0.3 / 1.1, 0.125 / 1.1]
    )
    bad = proposal(
        [("mild", [0.9, 0.3, 0.1]), ("moderate", [0.6, 0.3, 0.1]), ("severe", [0.4, 0.4, 0.2])]
    )
    assert not valid_proposal(bad)
    assert merge_policy(policy_slot, bad, 0.5) is None
    missing = proposal(
        [("mild", [0.8, 0.15, 0.05]), ("mild", [0.6, 0.3, 0.1]), ("severe", [0.4, 0.4, 0.2])]
    )
    assert not valid_proposal(missing)


def test_plan_validation_drops_violations() -> None:
    spec = make_spec()
    slots = {s.slot_id: s for s in spec.slots}
    plan = Plan(
        assignments=[
            Assignment(
                agent_role="link_researcher",
                slot_ids=["edge:nvda>tsmc:supplier:exists", "shock:analogues", "unknown"],
                guidance="g",
            ),
            Assignment(
                agent_role="link_researcher",
                slot_ids=["edge:nvda>tsmc:supplier:exists", "edge:nvda>mu:supplier:exists"],
                guidance="g",
            ),
            Assignment(
                agent_role="link_researcher",
                slot_ids=["edge:nvda>smci:customer:exists"],
                guidance="g",
            ),
            Assignment(
                agent_role="analogue_researcher", slot_ids=["shock:analogues"], guidance="g"
            ),
            Assignment(
                agent_role="player_profiler",
                slot_ids=["edge:nvda>mu:supplier:exposure"],
                guidance="g",
            ),
        ]
    )
    tasks = validate_plan(plan, slots, 1, ROUND_ONE_CAPS)
    assert [(t.key, t.slot_ids) for t in tasks] == [
        ("link_researcher:1:0", ("edge:nvda>tsmc:supplier:exists",)),
        ("link_researcher:1:1", ("edge:nvda>mu:supplier:exists",)),
        ("analogue_researcher:1:0", ("shock:analogues",)),
    ]
    assert tasks[0].role == AgentRole.LINK_RESEARCHER
    gap = validate_plan(plan, slots, 2, GAP_ROUND_CAPS, gap_slot)
    assert all(t.role == AgentRole.LINK_RESEARCHER for t in gap)
