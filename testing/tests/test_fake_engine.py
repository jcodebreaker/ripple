import re

import pytest

from ripple_contracts.enums import (
    DiffField,
    ShockClass,
    SlotKind,
    SlotStatus,
    Stage,
)
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_testing import FakeEngine, InMemoryKB, make_shock, make_snapshot, make_spec

ENGINE = FakeEngine()


@pytest.fixture(params=list(ShockClass))
def spec(request: pytest.FixtureRequest) -> ScenarioSpec:
    shock_class: ShockClass = request.param
    return make_spec(make_shock(shock_class))


def test_simulate_output_validates_for_both_shock_classes(spec: ScenarioSpec) -> None:
    snapshot = ENGINE.simulate(spec, Stage.V0, 1, 2000)
    assert Snapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    assert snapshot.preliminary is True
    assert snapshot.hub_id == spec.shock.target_id
    assert snapshot.nodes[0].entity_id == spec.shock.target_id
    assert [n.rank for n in snapshot.nodes] == list(range(len(snapshot.nodes)))
    assert len(snapshot.players) == 1
    shares = [h.share for h in snapshot.players[0].histogram]
    assert sum(shares) == pytest.approx(1.0)
    assert [s.probability for s in snapshot.scenarios] == shares


def test_simulate_is_deterministic(spec: ScenarioSpec) -> None:
    first = ENGINE.simulate(spec, Stage.FINAL, 2, 10000)
    assert ENGINE.simulate(spec, Stage.FINAL, 2, 10000).model_dump_json() == first.model_dump_json()
    assert ENGINE.simulate(spec, Stage.V1, 2, 10000).seed != first.seed
    assert first.preliminary is False


def test_quantiles_are_ordered_and_zero_before_onset(spec: ScenarioSpec) -> None:
    snapshot = ENGINE.simulate(spec, Stage.FINAL, 1, 2000)
    for node in snapshot.nodes:
        e = node.effect
        for i, point in enumerate(snapshot.grid):
            column = [e.p05[i], e.p10[i], e.p25[i], e.p50[i], e.p75[i], e.p90[i], e.p95[i]]
            assert column == sorted(column)
            assert node.total.p10[i] <= e.p50[i] <= node.total.p90[i]
            if point.t_hours <= node.onset_hours:
                assert column == [0.0] * 7
        widths = node.baseline.half_width_80
        assert widths == sorted(widths)


def test_effect_scales_with_exposure() -> None:
    kb = InMemoryKB()
    base = make_snapshot(make_spec(kb=kb))
    edge = kb.edges_between(["nvda", "smci"])[0]
    kb.upsert_edge(edge.model_copy(update={"exposure_mean": edge.exposure_mean / 2}))
    halved = make_snapshot(make_spec(kb=kb))
    before = next(n for n in base.nodes if n.entity_id == "smci").effect.p50[-1]
    after = next(n for n in halved.nodes if n.entity_id == "smci").effect.p50[-1]
    assert after == pytest.approx(before / 2, rel=1e-4)


def test_bands_widen_as_confidence_falls() -> None:
    kb = InMemoryKB()
    base = make_snapshot(make_spec(kb=kb))
    edge = kb.edges_between(["nvda", "tsmc"])[0]
    kb.upsert_edge(edge.model_copy(update={"confidence": 0.2}))
    doubtful = make_snapshot(make_spec(kb=kb))

    def width(snapshot: Snapshot) -> float:
        node = next(n for n in snapshot.nodes if n.entity_id == "tsmc")
        return node.effect.p90[-1] - node.effect.p10[-1]

    assert width(doubtful) > width(base)


def test_zero_spend_cut_gives_zero_effect() -> None:
    spec = make_spec(make_shock(ShockClass.CUSTOMER_SPEND_CUT, magnitude=0.0))
    snapshot = ENGINE.simulate(spec, Stage.FINAL, 1, 2000)
    assert all(v == 0.0 for n in snapshot.nodes for v in n.effect.p50)


def test_texts_have_no_digits_outside_value_ids(spec: ScenarioSpec) -> None:
    snapshot = ENGINE.simulate(spec, Stage.FINAL, 1, 2000)
    templates = [t for n in snapshot.nodes for t in (n.why, n.watch)]
    templates += [m.text for p in snapshot.players for m in p.moves]
    templates += [e.text for e in snapshot.timeline]
    for template in templates:
        stripped = re.sub(r"\{\{[^}]+\}\}", "", template.text)
        assert not re.search(r"\d", stripped), template.text
        for ref in template.refs:
            assert "{{" + ref + "}}" in template.text
            ENGINE.provenance(spec, snapshot, ref, InMemoryKB())


def test_coverage_opens_uncertain_slots(spec: ScenarioSpec) -> None:
    slots = ENGINE.coverage(spec)
    assert len(slots) == len(spec.slots)
    for slot in slots:
        assert slot.voi is not None
        assert 0.0 <= slot.voi <= 1.0
        if slot.kind == SlotKind.SHOCK_MAGNITUDE:
            assert slot.voi == 0.0
        if slot.voi >= 0.02 and slot.confidence < 0.8:
            assert slot.status == SlotStatus.OPEN
        else:
            assert slot.status == SlotStatus.KB


def test_diff_reports_changes_and_rank_prev() -> None:
    kb = InMemoryKB()
    before = make_spec(kb=kb)
    first = make_snapshot(before, stage=Stage.V0, version=1)
    edge = kb.edges_between(["nvda", "tsmc"])[0]
    kb.upsert_edge(edge.model_copy(update={"exposure_mean": 0.9, "confidence": 0.3}))
    after = make_spec(kb=kb)
    second = make_snapshot(after, stage=Stage.V1, version=2, previous=first)
    tsmc = next(n for n in second.nodes if n.entity_id == "tsmc")
    assert tsmc.rank_prev == next(n.rank for n in first.nodes if n.entity_id == "tsmc")
    items = ENGINE.diff(before, first, after, second)
    fields = {i.field for i in items if i.entity_id == "tsmc"}
    assert fields == {DiffField.MEDIAN, DiffField.RANGE, DiffField.RANK}
    assert {i.cause_slot_id for i in items} == {"edge:nvda>tsmc:supplier:exposure"}
    assert FakeEngine().diff(before, first, after, second) == items


def test_diff_of_one_spec_is_empty_at_any_stage_or_run_count(spec: ScenarioSpec) -> None:
    first = ENGINE.simulate(spec, Stage.V1, 1, 2000)
    final = ENGINE.simulate(spec, Stage.FINAL, 2, 10000, previous=first)
    assert ENGINE.diff(spec, first, spec, final) == []
    moved = first.model_copy(update={"nodes": list(reversed(first.nodes))})
    assert ENGINE.diff(spec, moved, spec, final) == []


def test_diff_rejects_a_spec_that_did_not_produce_the_snapshot(spec: ScenarioSpec) -> None:
    snapshot = ENGINE.simulate(spec, Stage.V0, 1, 2000)
    other = spec.model_copy(update={"input_hash": "0" * 64})
    with pytest.raises(ValidationFailed):
        ENGINE.diff(other, snapshot, spec, snapshot)
    with pytest.raises(ValidationFailed):
        ENGINE.diff(spec, snapshot, other, snapshot)


def test_diff_without_a_changed_slot_names_no_cause(spec: ScenarioSpec) -> None:
    first = ENGINE.simulate(spec, Stage.V0, 1, 2000)
    other = spec.model_copy(update={"input_hash": "0" * 64})
    node = first.nodes[1]
    shifted = node.model_copy(update={"rank": node.rank + 1})
    later = first.model_copy(
        update={"spec_hash": other.input_hash, "nodes": [first.nodes[0], shifted]}
    )
    items = ENGINE.diff(spec, first, other, later)
    assert [(i.field, i.cause_slot_id) for i in items] == [(DiffField.RANK, None)]


def test_provenance_resolves_every_value_id_form() -> None:
    kb = InMemoryKB()
    spec = make_spec(kb=kb)
    snapshot = ENGINE.simulate(spec, Stage.FINAL, 1, 2000)
    tsmc = next(n for n in snapshot.nodes if n.entity_id == "tsmc")
    trim = next(s for s in snapshot.scenarios if s.scenario_id == "trim")
    checks = {
        "n:tsmc:e:p50:final": (tsmc.effect.p50[-1], "pct"),
        "n:tsmc:e:p05:3": (tsmc.effect.p05[3], "pct"),
        "n:tsmc:t:p10:5": (tsmc.total.p10[5], "pct"),
        "n:tsmc:t:p90:final": (tsmc.total.p90[-1], "pct"),
        "n:tsmc:b:31": (tsmc.baseline.half_width_80[31], "pct"),
        "n:tsmc:mcap": (tsmc.mcap_usd, "usd"),
        "s:edge:nvda>tsmc:supplier:exposure": (0.12, "fraction"),
        "s:shock:priced_in": (0.05, "fraction"),
        "p:peer_buyers:hold": (0.7, "fraction"),
        "sc:trim:p": (0.2, "fraction"),
        "n:tsmc:t:p05:final": (tsmc.total.p05[-1], "pct"),
        "n:tsmc:t:p50:4": (tsmc.total.p50[4], "pct"),
        "n:tsmc:t:p95:final": (tsmc.total.p95[-1], "pct"),
        "n:tsmc:d:0": (tsmc.drivers[0].share, "fraction"),
        "sc:trim:hub": (trim.hub_p50_final, "pct"),
    }
    for value_id, (value, unit) in checks.items():
        resolved = ENGINE.provenance(spec, snapshot, value_id, kb)
        assert resolved.value == value
        assert resolved.unit == unit
    driver = ENGINE.provenance(spec, snapshot, "n:tsmc:d:0", kb)
    assert driver.drivers == [tsmc.drivers[0]]
    exposure = ENGINE.provenance(spec, snapshot, "n:tsmc:e:p50:final", kb)
    assert exposure.evidence
    assert exposure.evidence[0].quote in kb.document_text(
        kb.evidence([exposure.evidence[0].evidence_id])[0].claim.doc_id
    )


@pytest.mark.parametrize(
    ("value_id", "error"),
    [
        ("x:nvda", ValidationFailed),
        ("n:nope:e:p50:final", NotFoundError),
        ("n:tsmc:e:p51:final", ValidationFailed),
        ("n:tsmc:e:p50:99", ValidationFailed),
        ("n:tsmc:e:p50:x", ValidationFailed),
        ("s:shock:analogues", ValidationFailed),
        ("s:missing", ValidationFailed),
        ("n:tsmc:d:99", ValidationFailed),
        ("n:tsmc:t:p25:final", ValidationFailed),
        ("sc:trim:x", ValidationFailed),
        ("p:peer_buyers:dance", NotFoundError),
        ("sc:dance:p", NotFoundError),
    ],
)
def test_provenance_rejects_bad_value_ids(value_id: str, error: type[Exception]) -> None:
    spec = make_spec()
    snapshot = ENGINE.simulate(spec, Stage.FINAL, 1, 2000)
    with pytest.raises(error):
        ENGINE.provenance(spec, snapshot, value_id, InMemoryKB())
