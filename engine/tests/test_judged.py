from dataclasses import replace

import numpy as np
import pytest

from ripple_contracts.dists import (
    Bernoulli,
    BernoulliParams,
    Dist,
    LogNormal,
    LogNormalParams,
    Normal,
    NormalParams,
)
from ripple_contracts.enums import (
    Calendar,
    DistKind,
    LagClass,
    ShockClass,
    SlotKind,
    SlotStatus,
    Stage,
)
from ripple_contracts.judgement import (
    JudgedLink,
    JudgementSet,
    LinkEffect,
    ThemeEffect,
    neutral_link_effect,
    neutral_link_judgement,
    neutral_theme_effect,
)
from ripple_contracts.models import JUDGED_PIPELINE_VERSION, Edge, ScenarioSpec, Slot
from ripple_contracts.refs import THEME_GAIN, EdgeSlot, SlotRef
from ripple_contracts.results import ThemeTerm
from ripple_engine import create_engine
from ripple_engine.params.draws import Streams
from ripple_engine.plan.model import compile_model
from ripple_engine.plan.sampling import draw, fix_slot, mean_draws, redraw
from ripple_engine.sensitivity.diff import attribute
from ripple_engine.simulate.drivers import node_terms
from ripple_engine.simulate.paths import final_effect
from ripple_engine.simulate.run import run
from ripple_engine.spec.build import verify_hash, with_hash
from ripple_engine.spec.judged import JudgementMismatchError, apply_judgements, link_slots
from ripple_engine.spec.routes import DRIFT_ONSET, FAST_ONSET, judged_timing
from ripple_testing.engine import simulate_raw
from ripple_testing.fake_judgement import FAKE_MANIFEST, fake_judgement_set, first_hop_edges

SEED = 20261205
RUNS = 2000
SLACK = 0.02


def judged_link(edge_id: str, effect: LinkEffect) -> JudgedLink:
    return JudgedLink(judgement=neutral_link_judgement(edge_id, "A reading."), effect=effect)


def effect(p_reach: float = 1.0, gain: float = 1.0, **extra: object) -> LinkEffect:
    values = {
        "p_reach": p_reach,
        "p_same": None,
        "gain_mean": gain,
        "gain_sigma": 0.5,
        "lag_class": None,
        "weight": 0.75,
    }
    return LinkEffect.model_validate({**values, **extra})


def with_slots(spec: ScenarioSpec, slots: list[Slot]) -> ScenarioSpec:
    return with_hash(spec.model_copy(update={"slots": [*spec.slots, *slots]}))


def judged_slot(ref: SlotRef, kind: SlotKind, dist: Dist) -> Slot:
    return Slot(
        slot_id=str(ref),
        kind=kind,
        subject_id="x",
        label="A reading",
        dist=dist,
        confidence=0.6,
        n_eff=1.0,
        status=SlotStatus.FILLED,
    )


def theme(mu: float, sigma: float = 0.0) -> Slot:
    dist = Normal(kind=DistKind.NORMAL, params=NormalParams(mu=mu, sigma=sigma))
    return judged_slot(THEME_GAIN, SlotKind.THEME_GAIN, dist)


def neutral_slots(spec: ScenarioSpec) -> list[Slot]:
    reach = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=1.0))
    gain = LogNormal(kind=DistKind.LOGNORMAL, params=LogNormalParams(median=1.0, sigma=0.0))
    slots = [theme(1.0)]
    for edge in first_hop_edges(spec):
        slots.append(judged_slot(EdgeSlot(edge.ref, "reach"), SlotKind.EDGE_REACH, reach))
        slots.append(judged_slot(EdgeSlot(edge.ref, "gain"), SlotKind.EDGE_GAIN, gain))
    return slots


def with_links(spec: ScenarioSpec, links: list[JudgedLink], sector: bool = False) -> JudgementSet:
    found = fake_judgement_set(spec)
    return found.model_copy(update={"links": links, "sector": found.sector if sector else None})


def test_neutral_judgement_slots_leave_every_array_bit_identical(any_spec: ScenarioSpec) -> None:
    judged = with_slots(any_spec, neutral_slots(any_spec))
    plain, neutral = simulate_raw(any_spec, RUNS, SEED), simulate_raw(judged, RUNS, SEED)
    assert np.array_equal(plain.final, neutral.final)
    assert np.array_equal(plain.outcome.sec, neutral.outcome.sec)
    for name in ("r1", "drift", "f1", "fd", "g", "gd", "demand"):
        assert np.array_equal(
            getattr(plain.outcome.primary, name), getattr(neutral.outcome.primary, name)
        )
    assert node_terms(compile_model(any_spec)) == node_terms(compile_model(judged))
    links = [judged_link(e.edge_id, neutral_link_effect()) for e in first_hop_edges(any_spec)]
    unchanged = with_links(any_spec, links).model_copy(
        update={"sector": fake_judgement_set(any_spec).sector}
    )
    sector = unchanged.sector
    assert sector is not None
    neutral_sector = sector.model_copy(update={"effect": neutral_theme_effect()})
    assert apply_judgements(any_spec, unchanged.model_copy(update={"sector": neutral_sector})) == (
        any_spec
    )


def lowered(spec: ScenarioSpec, edge: Edge, p_reach: float, gain: float) -> ScenarioSpec:
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    link = judged_link(edge.edge_id, effect(min(p_reach, 0.999), gain))
    return with_slots(spec, link_slots(edge, link, names))


def edge_median(spec: ScenarioSpec, edge: Edge) -> float:
    model = compile_model(spec)
    draws = draw(model, Streams(SEED), RUNS)
    column = [e.edge_id for e in model.layout.edges].index(edge.edge_id)
    exists = draws.exists.copy()
    exists[:, column] = 0.0
    node = model.layout.index(edge.dst_id)
    full = final_effect(model, run(model, draws))[:, node]
    without = final_effect(model, run(model, replace(draws, exists=exists)))[:, node]
    return abs(float(np.median(full - without)))


def test_lower_reach_or_gain_never_raises_the_edge_effect(any_spec: ScenarioSpec) -> None:
    moved: set[str] = set()
    for edge in first_hop_edges(any_spec):
        for p_reach, gain in ((1.0, 2.0), (0.8, 1.0)):
            before = edge_median(lowered(any_spec, edge, p_reach, gain), edge)
            cases = (("reach", 0.5 * p_reach, gain), ("gain", p_reach, 0.5 * gain))
            for name, lower_p, lower_gain in cases:
                after = edge_median(lowered(any_spec, edge, lower_p, lower_gain), edge)
                assert after <= before * (1.0 + SLACK) + 1e-12, edge.edge_id
                if after < 0.9 * before:
                    moved.add(name)
    demand_led = any_spec.shock.shock_class == ShockClass.CUSTOMER_SPEND_CUT
    assert moved >= ({"reach"} if demand_led else {"reach", "gain"})


def test_theme_gain_of_minus_one_mirrors_the_theme_term(any_spec: ScenarioSpec) -> None:
    mirrored = with_slots(any_spec, [theme(-1.0)])
    plain, flipped = simulate_raw(any_spec, RUNS, SEED), simulate_raw(mirrored, RUNS, SEED)
    assert np.any(plain.outcome.primary.f1)
    assert np.array_equal(flipped.outcome.primary.f1, -plain.outcome.primary.f1)
    assert np.array_equal(flipped.outcome.primary.fd, -plain.outcome.primary.fd)
    assert np.array_equal(flipped.outcome.primary.g, plain.outcome.primary.g)
    before, after = node_terms(compile_model(any_spec)), node_terms(compile_model(mirrored))
    for old, new in zip(before, after, strict=True):
        for a, b in zip(old, new, strict=True):
            assert b.value == (-a.value if isinstance(a, ThemeTerm) else a.value)


def judged_spec(spec: ScenarioSpec, scale: float) -> tuple[ScenarioSpec, list[SlotRef]]:
    edge = first_hop_edges(spec)[1]
    reach = Bernoulli(kind=DistKind.BERNOULLI, params=BernoulliParams(p=0.6 * scale))
    gain = LogNormal(kind=DistKind.LOGNORMAL, params=LogNormalParams(median=2.0 * scale, sigma=0.5))
    refs: list[SlotRef] = [EdgeSlot(edge.ref, "reach"), EdgeSlot(edge.ref, "gain"), THEME_GAIN]
    slots = [
        judged_slot(refs[0], SlotKind.EDGE_REACH, reach),
        judged_slot(refs[1], SlotKind.EDGE_GAIN, gain),
        theme(0.5 * scale, 0.3),
    ]
    return with_slots(spec, slots), refs


def test_fix_slot_redraw_and_attribution_name_the_judged_slots(any_spec: ScenarioSpec) -> None:
    spec, refs = judged_spec(any_spec, 1.0)
    model = compile_model(spec)
    draws, means = draw(model, Streams(SEED), RUNS), mean_draws(model)
    column = [e.edge_id for e in model.layout.edges].index(first_hop_edges(spec)[1].edge_id)
    for name, ref in (("reach", refs[0]), ("gain", refs[1])):
        fixed = fix_slot(draws, model, ref)
        again = redraw(fixed, model, Streams(SEED), ref)
        assert np.all(getattr(fixed, name)[:, column] == getattr(means, name)[0, column])
        assert np.array_equal(getattr(again, name), getattr(draws, name))
        assert np.array_equal(fixed.exposure, draws.exposure)
    assert means.gain[0, column] == pytest.approx(2.0 * np.exp(0.125))
    assert np.all(fix_slot(draws, model, THEME_GAIN).theme_gain == 0.5)
    again = redraw(fix_slot(draws, model, THEME_GAIN), model, Streams(SEED), THEME_GAIN)
    assert np.array_equal(again.theme_gain, draws.theme_gain)
    previous, _ = judged_spec(any_spec, 0.5)
    old = {s.slot_id: s for s in previous.slots}
    for ref in refs:
        slots = [old[s.slot_id] if s.slot_id == str(ref) else s for s in spec.slots]
        before = with_hash(spec.model_copy(update={"slots": slots}))
        found = attribute(before, spec, SEED, [str(ref)])
        assert found.passes[str(ref)] == found.whole
        assert found.base != found.whole


def test_judged_timing_never_makes_an_asian_name_immediate(key_spec: ScenarioSpec) -> None:
    entity = key_spec.nodes[1].entity
    for calendar in Calendar:
        local = entity.model_copy(update={"calendar": calendar})
        us = calendar is Calendar.US
        assert judged_timing(local, LagClass.IMMEDIATE) == (
            (LagClass.IMMEDIATE, FAST_ONSET[calendar])
            if us
            else (LagClass.NEXT_SESSION, FAST_ONSET[calendar])
        )
        assert judged_timing(local, LagClass.NEXT_SESSION) == (
            LagClass.NEXT_SESSION,
            DRIFT_ONSET[calendar] if us else FAST_ONSET[calendar],
        )
        assert judged_timing(local, LagClass.DRIFT) == (LagClass.DRIFT, DRIFT_ONSET[calendar])
    edge = next(e for e in first_hop_edges(key_spec) if e.dst_id == "skhynix")
    immediate = effect(lag_class=LagClass.IMMEDIATE)
    judged = apply_judgements(
        key_spec, with_links(key_spec, [judged_link(edge.edge_id, immediate)])
    )
    node = next(n for n in judged.nodes if n.entity.entity_id == "skhynix")
    assert node.entity.calendar is Calendar.KR
    assert (node.lag_class, node.onset_hours) == (LagClass.NEXT_SESSION, FAST_ONSET[Calendar.KR])


def test_apply_judgements_writes_slots_only_for_first_hop_edges(any_spec: ScenarioSpec) -> None:
    hub = any_spec.shock.target_id
    first = first_hop_edges(any_spec)
    later = next(e for e in any_spec.edges if e.src_id != hub)
    lowered_effect = effect(p_reach=0.5, gain=0.5)
    opposite = effect(p_same=0.1)
    links = [
        judged_link(first[0].edge_id, lowered_effect),
        judged_link(first[1].edge_id, opposite),
        judged_link(later.edge_id, lowered_effect),
        judged_link("zzz>yyy:supplier", lowered_effect),
    ]
    judged = create_engine().apply_judgements(any_spec, with_links(any_spec, links, sector=True))
    verify_hash(judged)
    assert judged.pipeline_version == JUDGED_PIPELINE_VERSION
    assert judged.spec_version == any_spec.spec_version + 1
    new = {s.slot_id: s for s in judged.slots if s.owner == "link_judge"}
    assert set(new) == {
        f"edge:{first[0].edge_id}:reach",
        f"edge:{first[0].edge_id}:gain",
        f"edge:{first[1].edge_id}:gain",
        f"edge:{first[1].edge_id}:sign",
        str(THEME_GAIN),
    }
    assert all(s.status is SlotStatus.FILLED and s.n_eff == 1.0 for s in new.values())
    assert [s.slot_id for s in judged.slots][: len(any_spec.slots)] == [
        s.slot_id for s in any_spec.slots
    ]
    model = compile_model(judged)
    index = [e.edge_id for e in model.layout.edges].index(first[1].edge_id)
    sign = mean_draws(model).sign[0, index]
    assert sign == pytest.approx(-0.8)
    assert create_engine().simulate(judged, Stage.FINAL, 200).nodes


def test_apply_judgements_refuses_a_foreign_map_or_a_judged_spec(cut_spec: ScenarioSpec) -> None:
    foreign = FAKE_MANIFEST.model_copy(update={"map_version": "jmap-0"})
    with pytest.raises(JudgementMismatchError, match="jmap-0"):
        apply_judgements(cut_spec, fake_judgement_set(cut_spec, manifest=foreign))
    judged = apply_judgements(cut_spec, fake_judgement_set(cut_spec))
    with pytest.raises(JudgementMismatchError, match="already"):
        apply_judgements(judged, fake_judgement_set(cut_spec))


def test_theme_reading_that_keeps_the_mean_writes_nothing(cut_spec: ScenarioSpec) -> None:
    found = fake_judgement_set(cut_spec)
    sector = found.sector
    assert sector is not None
    kept = sector.model_copy(update={"effect": ThemeEffect(mean=1.0, sigma=0.3, weight=0.75)})
    assert apply_judgements(cut_spec, found.model_copy(update={"links": [], "sector": kept})) == (
        cut_spec
    )
