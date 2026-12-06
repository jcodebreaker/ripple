import math
from datetime import date
from itertools import product

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from ripple_contracts.enums import (
    Calendar,
    Direction,
    JudgeConfidence,
    JudgedTiming,
    LagClass,
    Mechanism,
    PackMode,
    Reach,
    SectorCall,
    SectorStrength,
    ShockClass,
    SlotKind,
    SlotStatus,
    Strength,
)
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.judgement import (
    CONFIDENCE_WEIGHT,
    GAIN_SIGMA,
    J_MAP_SHA256,
    J_MAP_VERSION,
    LINK_NAMES,
    NOT_IMMEDIATE,
    REACH_TARGET,
    SEAL_GENESIS,
    SECTOR_STRENGTH,
    SLOT_CONFIDENCE,
    STRENGTH_TARGET,
    THEME_SIGMA,
    BaselineSign,
    JudgedLink,
    JudgedSector,
    JudgeManifest,
    JudgePack,
    LinkEffect,
    LinkJudgement,
    SealedJudgement,
    SectorJudgement,
    SignRule,
    gain_dist,
    jmap_sha256,
    judgement_key,
    link_effect,
    mean_multiplier,
    neutral_link_effect,
    neutral_theme_effect,
    pack_hash,
    rank_score,
    rationale_ok,
    rationale_template,
    reach_dist,
    recentre,
    recompute_effects,
    render_rationale,
    seal_hash,
    seal_matches_freeze,
    seals_valid,
    sign_dist,
    theme_effect,
)
from ripple_contracts.models import Slot
from ripple_contracts.refs import THEME_GAIN, EdgeSlot, parse_slot_ref
from ripple_testing.fake_judgement import (
    FAKE_FREEZE,
    FAKE_MANIFEST,
    fake_judgement_set,
    fake_pack,
    fake_seal,
)
from ripple_testing.specs import load_spec

RULES: tuple[SignRule, ...] = ("same", "from_input")
JUDGEMENTS = st.builds(
    LinkJudgement,
    edge_id=st.just("hub>dst:supplier"),
    reach=st.sampled_from(Reach),
    direction=st.sampled_from(Direction),
    strength=st.sampled_from(Strength),
    timing=st.one_of(st.none(), st.sampled_from(JudgedTiming)),
    confidence=st.sampled_from(JudgeConfidence),
    mechanism=st.sampled_from(Mechanism),
    rationale=st.just("Why."),
)


def _judgement(
    reach: Reach = Reach.YES,
    direction: Direction = Direction.UNCLEAR,
    strength: Strength = Strength.TYPICAL,
    confidence: JudgeConfidence = JudgeConfidence.HIGH,
    timing: JudgedTiming | None = None,
) -> LinkJudgement:
    return LinkJudgement(
        edge_id="hub>dst:rival",
        reach=reach,
        direction=direction,
        strength=strength,
        timing=timing,
        confidence=confidence,
        mechanism=Mechanism.MIXED,
        rationale="Why.",
    )


def _sign_mean(effect: LinkEffect, sign_prior: float) -> float:
    dist = sign_dist(effect)
    return 2.0 * (sign_prior if dist is None else dist.params.p) - 1.0


def test_jmap_v1_tables_are_the_registered_values() -> None:
    assert J_MAP_VERSION == "jmap-1"
    assert dict(REACH_TARGET) == {"no": 0.05, "unlikely": 0.30, "possible": 0.70, "yes": 1.0}
    assert dict(STRENGTH_TARGET) == {
        "much_weaker": 0.25,
        "weaker": 0.5,
        "typical": 1.0,
        "stronger": 2.0,
        "much_stronger": 4.0,
    }
    assert dict(CONFIDENCE_WEIGHT) == {"low": 0.40, "medium": 0.75, "high": 1.0}
    assert dict(GAIN_SIGMA) == {"low": 0.80, "medium": 0.50, "high": 0.25}
    assert dict(SLOT_CONFIDENCE) == {"low": 0.4, "medium": 0.6, "high": 0.8}
    assert dict(SECTOR_STRENGTH) == {"weaker": 0.5, "typical": 1.0, "stronger": 1.5}
    assert dict(THEME_SIGMA) == {"low": 0.5, "medium": 0.3, "high": 0.15}
    assert jmap_sha256() == J_MAP_SHA256


def test_high_confidence_reproduces_the_targets() -> None:
    for reach, strength, rule in product(Reach, Strength, RULES):
        effect = link_effect(_judgement(reach, strength=strength), rule, Calendar.US)
        assert effect.p_reach == REACH_TARGET[reach]
        assert effect.gain_mean == STRENGTH_TARGET[strength]
        neutral = effect == neutral_link_effect()
        assert effect.gain_sigma == (0.0 if neutral else GAIN_SIGMA[JudgeConfidence.HIGH])
    flips = {"high": 0.03, "medium": 0.1475, "low": 0.312}
    for confidence in JudgeConfidence:
        opposite = _judgement(direction=Direction.OPPOSITE, confidence=confidence)
        for rule in RULES:
            assert link_effect(opposite, rule, Calendar.US).p_same == pytest.approx(
                flips[confidence], abs=1e-12
            )
    same = _judgement(direction=Direction.SAME)
    assert link_effect(same, "same", Calendar.US).p_same is None
    assert link_effect(same, "from_input", Calendar.US).p_same == pytest.approx(0.97)
    for sector_call, sector_strength in product(SectorCall, SectorStrength):
        sector = SectorJudgement(
            call=sector_call,
            strength=sector_strength,
            confidence=JudgeConfidence.HIGH,
            rationale="x",
        )
        target = {"with_hub": 1.0, "against_hub": -1.0, "none": 0.0}[sector_call]
        assert theme_effect(sector, 1).mean == target * SECTOR_STRENGTH[sector_strength]
        assert theme_effect(sector, -1).mean == -target * SECTOR_STRENGTH[sector_strength]


def test_neutral_inputs_give_neutral_at_any_confidence() -> None:
    for confidence, rule in product(JudgeConfidence, RULES):
        effect = link_effect(_judgement(confidence=confidence), rule, Calendar.TW)
        assert effect == neutral_link_effect()
        assert mean_multiplier(effect, 0.95) == pytest.approx(0.9)
        pairs: tuple[tuple[SectorCall, BaselineSign], ...] = (
            (SectorCall.WITH_HUB, 1),
            (SectorCall.AGAINST_HUB, -1),
        )
        for call, baseline in pairs:
            sector = SectorJudgement(
                call=call, strength=SectorStrength.TYPICAL, confidence=confidence, rationale="x"
            )
            assert theme_effect(sector, baseline) == neutral_theme_effect()


def test_gain_slot_has_mean_gain_mean() -> None:
    rng = np.random.default_rng(20261206)
    z = rng.standard_normal(2_000_000)
    for strength, confidence in product(Strength, JudgeConfidence):
        effect = link_effect(
            _judgement(strength=strength, confidence=confidence), "same", Calendar.US
        )
        params = gain_dist(effect).params
        assert params.median * math.exp(params.sigma**2 / 2) == pytest.approx(effect.gain_mean)
        sampled = float(np.mean(params.median * np.exp(params.sigma * z)))
        assert sampled == pytest.approx(effect.gain_mean, rel=5e-3)


@given(
    JUDGEMENTS,
    st.sampled_from(RULES),
    st.sampled_from(Calendar),
    st.floats(min_value=0.0, max_value=1.0),
)
def test_every_judgement_maps_inside_the_bounds(
    judgement: LinkJudgement, rule: SignRule, calendar: Calendar, sign_prior: float
) -> None:
    effect = link_effect(judgement, rule, calendar)
    assert 0.0 < effect.p_reach <= 1.0
    assert 0.25 <= effect.gain_mean <= 4.0
    assert effect.p_same is None or 0.0 < effect.p_same < 1.0
    if calendar in NOT_IMMEDIATE:
        assert effect.lag_class is not LagClass.IMMEDIATE
    gain = gain_dist(effect).params
    gain_mean = gain.median * math.exp(gain.sigma**2 / 2)
    slot_means = reach_dist(effect).params.p * gain_mean * _sign_mean(effect, sign_prior)
    assert mean_multiplier(effect, sign_prior) == pytest.approx(slot_means, rel=1e-12, abs=1e-15)


def test_rank_score_neutral_monotone_and_blind_to_direction() -> None:
    neutral = link_effect(_judgement(), "same", Calendar.US)
    assert rank_score(0.9, 0.25, 0.5, neutral) == 0.9 * 0.25**0.5
    reaches = [link_effect(_judgement(reach=r), "same", Calendar.US) for r in Reach]
    strengths = [link_effect(_judgement(strength=s), "same", Calendar.US) for s in Strength]
    for ordered in (reaches, strengths):
        scores = [rank_score(0.9, 0.25, 0.5, e) for e in ordered]
        assert scores == sorted(scores)
    for direction in Direction:
        effect = link_effect(_judgement(direction=direction), "from_input", Calendar.US)
        assert rank_score(0.9, 0.25, 0.5, effect) == rank_score(0.9, 0.25, 0.5, neutral)


def test_recentring_moves_by_the_smallest_step_and_is_symmetric() -> None:
    eight = [Strength.STRONGER] * 5 + [Strength.MUCH_STRONGER] * 2 + [Strength.TYPICAL]
    assert recentre(eight) == [Strength.TYPICAL] * 5 + [Strength.STRONGER] * 2 + [Strength.WEAKER]
    assert recentre(eight[:7]) == eight[:7]
    assert recentre([Strength.MUCH_WEAKER] * 8) == [Strength.TYPICAL] * 8
    assert recentre([Strength.MUCH_STRONGER] * 8) == [Strength.TYPICAL] * 8
    weak_split = [Strength.MUCH_WEAKER] * 4 + [Strength.TYPICAL] * 4
    strong_split = [Strength.TYPICAL] * 4 + [Strength.MUCH_STRONGER] * 4
    assert recentre(weak_split) == weak_split
    assert recentre(strong_split) == strong_split
    below = [Strength.MUCH_WEAKER] * 4 + [Strength.WEAKER] * 4
    above = [Strength.MUCH_STRONGER] * 4 + [Strength.STRONGER] * 4
    assert recentre(below) == [Strength.WEAKER] * 4 + [Strength.TYPICAL] * 4
    assert recentre(above) == [Strength.STRONGER] * 4 + [Strength.TYPICAL] * 4


def test_pack_refuses_unordered_or_repeated_ids() -> None:
    pack = fake_pack(load_spec(ShockClass.KEY_PERSON_DEPARTURE))
    data = pack.model_dump(mode="json")
    assert JudgePack.model_validate(data) == pack
    edges, passages = data["edges"], data["passages"]
    duplicated_evidence = dict(edges[0], evidence=edges[0]["evidence"] * 2)
    broken = [
        dict(data, edges=list(reversed(edges))),
        dict(data, edges=[edges[0], *edges]),
        dict(data, passages=[*passages, passages[0]]),
        dict(data, edges=[duplicated_evidence, *edges[1:]]),
        dict(data, edges=[dict(edges[0], src_id="other"), *edges[1:]]),
    ]
    for case in broken:
        with pytest.raises(ValidationError):
            JudgePack.model_validate(case)


def test_versions_and_frozen_settings_are_closed() -> None:
    data = FAKE_MANIFEST.model_dump(mode="json")
    assert data["fallbacks"] is False
    for field, value in (
        ("effort", "high"),
        ("fallbacks", True),
        ("map_version", "jmap-2"),
        ("schema_version", "judge-2"),
        ("pack_rules_version", "pack-2"),
    ):
        with pytest.raises(ValidationError):
            JudgeManifest.model_validate(dict(data, **{field: value}))
    pack = fake_pack(load_spec(ShockClass.KEY_PERSON_DEPARTURE)).model_dump(mode="json")
    with pytest.raises(ValidationError):
        JudgePack.model_validate(dict(pack, map_version="jmap-2"))
    digest = pack_hash(fake_pack(load_spec(ShockClass.KEY_PERSON_DEPARTURE)))
    other = FAKE_MANIFEST.model_copy(update={"samples": 5})
    assert judgement_key(digest, other) != judgement_key(digest, FAKE_MANIFEST)


def test_checked_rationale_is_a_digit_free_template() -> None:
    names = {"hub": ["Nvidia"], "dst": ["3M Company", "3M"]}
    raw = "Nvidia buys adhesives from 3M, so 3M Company sees the order cut."
    template = rationale_template(raw, names)
    assert template == "{hub} buys adhesives from {dst}, so {dst} sees the order cut."
    assert rationale_ok(template, LINK_NAMES)
    assert render_rationale(template, {"hub": "Nvidia", "dst": "3M"}).startswith("Nvidia buys")
    for bad in (
        "Orders fall by a third, about 30 units.",
        "Margins fall {other}.",
        "See www.example.com for more.",
        "Costs rise in $ terms.",
        "x" * 241,
        "Two\nlines.",
    ):
        assert not rationale_ok(bad, LINK_NAMES)
    judgement = _judgement().model_copy(update={"rationale": raw})
    effect = link_effect(_judgement(reach=Reach.NO), "same", Calendar.US)
    with pytest.raises(ValidationError):
        JudgedLink(judgement=judgement, effect=effect)
    checked = judgement.model_copy(update={"rationale": template})
    assert JudgedLink(judgement=checked, samples=[judgement], effect=effect).samples == [judgement]
    sector = SectorJudgement(
        call=SectorCall.NONE,
        strength=SectorStrength.TYPICAL,
        confidence=JudgeConfidence.LOW,
        rationale="{dst} moves alone.",
    )
    with pytest.raises(ValidationError):
        JudgedSector(judgement=sector, effect=theme_effect(sector, 1))


def test_seal_chain_verifies_and_detects_tampering() -> None:
    nvda = load_spec(ShockClass.KEY_PERSON_DEPARTURE)
    first = fake_seal(nvda, date(2026, 12, 7))
    second = fake_seal(load_spec(ShockClass.CUSTOMER_SPEND_CUT), date(2026, 12, 8), first.seal_hash)
    assert first.prev_hash == SEAL_GENESIS
    assert seals_valid([first, second])
    assert seal_matches_freeze(first, FAKE_FREEZE)
    assert not seal_matches_freeze(first, FAKE_FREEZE.model_copy(update={"seed": 1}))
    assert recompute_effects(first.judgement_set, first.pack) == first.judgement_set
    assert not seals_valid([second])
    assert not seals_valid([second, first])
    again = fake_seal(nvda, date(2026, 12, 7), second.seal_hash)
    assert not seals_valid([first, second, again])

    def resealed(record: SealedJudgement) -> SealedJudgement:
        return record.model_copy(update={"seal_hash": seal_hash(record)})

    links = first.judgement_set.links
    flipped = links[2].model_copy(update={"effect": links[1].effect})
    judged = first.judgement_set.model_copy(update={"links": [links[0], links[1], flipped]})
    hub_day = first.pack.model_copy(update={"mode": PackMode.HYPOTHETICAL})
    freeze = FAKE_FREEZE.model_copy(
        update={"judge": FAKE_MANIFEST.model_copy(update={"samples": 5})}
    )
    tampered = [
        first.model_copy(update={"day": date(2026, 12, 6)}),
        first.model_copy(update={"judgement_set": judged}),
        first.model_copy(update={"pack": first.pack.model_copy(update={"hub_direction": "up"})}),
        first.model_copy(update={"pack": hub_day}),
        first.model_copy(update={"hub_id": "msft"}),
        first.model_copy(update={"freeze": freeze}),
    ]
    for record in tampered:
        assert not seals_valid([record])
        assert not seals_valid([resealed(record)])
    with pytest.raises(ValidationError):
        SealedJudgement.model_validate(dict(first.model_dump(mode="json"), day="2026-12-06"))
    msft_set = fake_judgement_set(load_spec(ShockClass.CUSTOMER_SPEND_CUT), day=date(2026, 12, 7))
    with pytest.raises(ValidationError):
        SealedJudgement.model_validate(
            dict(first.model_dump(mode="json"), judgement_set=msft_set.model_dump(mode="json"))
        )


def test_judgement_slots_hash_numbers_not_wording() -> None:
    for shock_class in ShockClass:
        spec = load_spec(shock_class)
        assert not {SlotKind.EDGE_REACH, SlotKind.EDGE_GAIN, SlotKind.THEME_GAIN} & {
            s.kind for s in spec.slots
        }
        assert spec_input_hash(spec) == spec.input_hash
    spec = load_spec(ShockClass.KEY_PERSON_DEPARTURE)
    edge = spec.edges[0]
    effect = link_effect(_judgement(strength=Strength.STRONGER), "same", Calendar.US)
    gain = Slot(
        slot_id=str(EdgeSlot(edge.ref, "gain")),
        kind=SlotKind.EDGE_GAIN,
        subject_id=edge.edge_id,
        label="Link strength for this shock",
        dist=gain_dist(effect),
        confidence=SLOT_CONFIDENCE[JudgeConfidence.HIGH],
        n_eff=1.0,
        status=SlotStatus.FILLED,
        owner="link_judge",
    )
    assert parse_slot_ref(gain.slot_id) == EdgeSlot(edge.ref, "gain")
    assert parse_slot_ref(str(THEME_GAIN)) == THEME_GAIN
    judged = spec.model_copy(update={"slots": [*spec.slots, gain]})
    assert spec_input_hash(judged) != spec.input_hash
    reworded = gain.model_copy(update={"label": "Other words", "owner": None})
    assert spec_input_hash(spec.model_copy(update={"slots": [*spec.slots, reworded]})) == (
        spec_input_hash(judged)
    )
    weaker = gain.model_copy(
        update={"dist": gain_dist(link_effect(_judgement(), "same", Calendar.US))}
    )
    assert spec_input_hash(spec.model_copy(update={"slots": [*spec.slots, weaker]})) != (
        spec_input_hash(judged)
    )
