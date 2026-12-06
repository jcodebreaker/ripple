import json
import math
from datetime import date
from itertools import product

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from ripple_contracts.enums import (
    Calendar,
    Direction,
    JudgeConfidence,
    JudgedTiming,
    LagClass,
    Mechanism,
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
    NOT_IMMEDIATE,
    REACH_TARGET,
    SEAL_GENESIS,
    SECTOR_STRENGTH,
    SLOT_CONFIDENCE,
    STRENGTH_TARGET,
    THEME_SIGMA,
    BaselineSign,
    JudgePack,
    LinkEffect,
    LinkJudgement,
    SectorJudgement,
    SignRule,
    gain_dist,
    is_neutral_link,
    jmap_sha256,
    judgement_key,
    link_effect,
    mean_multiplier,
    pack_hash,
    rank_score,
    reach_dist,
    recentre,
    seal_hash,
    seals_valid,
    sign_dist,
    theme_effect,
)
from ripple_contracts.models import Slot
from ripple_contracts.refs import THEME_GAIN, EdgeSlot, parse_slot_ref
from ripple_testing.fake_judgement import FAKE_MANIFEST, fake_pack, fake_seal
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


def _sign_mean(effect: LinkEffect) -> float:
    dist = sign_dist(effect)
    return 1.0 if dist is None else 2.0 * dist.params.p - 1.0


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
        assert effect.gain_sigma == GAIN_SIGMA[JudgeConfidence.HIGH]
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
        assert is_neutral_link(effect)
        assert mean_multiplier(effect) == 1.0
        pairs: tuple[tuple[SectorCall, BaselineSign], ...] = (
            (SectorCall.WITH_HUB, 1),
            (SectorCall.AGAINST_HUB, -1),
        )
        for call, baseline in pairs:
            sector = SectorJudgement(
                call=call, strength=SectorStrength.TYPICAL, confidence=confidence, rationale="x"
            )
            assert theme_effect(sector, baseline).mean == 1.0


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


@given(JUDGEMENTS, st.sampled_from(RULES), st.sampled_from(Calendar))
def test_every_judgement_maps_inside_the_bounds(
    judgement: LinkJudgement, rule: SignRule, calendar: Calendar
) -> None:
    effect = link_effect(judgement, rule, calendar)
    assert 0.0 < effect.p_reach <= 1.0
    assert 0.25 <= effect.gain_mean <= 4.0
    assert effect.p_same is None or 0.0 < effect.p_same < 1.0
    if calendar in NOT_IMMEDIATE:
        assert effect.lag_class is not LagClass.IMMEDIATE
    gain = gain_dist(effect).params
    gain_mean = gain.median * math.exp(gain.sigma**2 / 2)
    slot_means = reach_dist(effect).params.p * gain_mean * _sign_mean(effect)
    assert mean_multiplier(effect) == pytest.approx(slot_means, rel=1e-12)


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


def test_recentring_brings_the_median_to_typical() -> None:
    eight = [Strength.STRONGER] * 5 + [Strength.MUCH_STRONGER] * 2 + [Strength.TYPICAL]
    assert recentre(eight) == [Strength.TYPICAL] * 5 + [Strength.STRONGER] * 2 + [Strength.WEAKER]
    assert recentre(eight[:7]) == eight[:7]
    low = [Strength.MUCH_WEAKER] * 8
    assert recentre(low) == [Strength.TYPICAL] * 8


def test_pack_and_key_hashes_ignore_field_order() -> None:
    pack = fake_pack(load_spec(ShockClass.KEY_PERSON_DEPARTURE))
    data = json.loads(pack.model_dump_json())
    reordered = {k: data[k] for k in reversed(list(data))}
    reordered["edges"] = [{k: e[k] for k in reversed(list(e))} for e in data["edges"]]
    same = JudgePack.model_validate_json(json.dumps(reordered))
    assert pack_hash(same) == pack_hash(pack)
    manifest = FAKE_MANIFEST.model_validate_json(
        json.dumps(dict(reversed(list(FAKE_MANIFEST.model_dump(mode="json").items()))))
    )
    assert judgement_key(pack_hash(same), manifest) == judgement_key(pack_hash(pack), FAKE_MANIFEST)
    edited = pack.model_copy(update={"hub_direction": "down"})
    assert pack_hash(edited) != pack_hash(pack)
    other = FAKE_MANIFEST.model_copy(update={"samples": 5})
    assert judgement_key(pack_hash(pack), other) != judgement_key(pack_hash(pack), FAKE_MANIFEST)


def test_seal_chain_verifies_and_detects_tampering() -> None:
    first = fake_seal(load_spec(ShockClass.KEY_PERSON_DEPARTURE), date(2026, 12, 7))
    second = fake_seal(load_spec(ShockClass.CUSTOMER_SPEND_CUT), date(2026, 12, 8), first.seal_hash)
    assert first.prev_hash == SEAL_GENESIS
    assert seals_valid([first, second])
    assert not seals_valid([second])
    assert not seals_valid([second, first])
    moved = first.model_copy(update={"day": date(2026, 12, 6)})
    assert not seals_valid([moved, second])
    resealed = moved.model_copy(update={"seal_hash": seal_hash(moved)})
    assert seals_valid([resealed])
    assert not seals_valid([resealed, second])
    links = first.judgement_set.links
    flipped = links[2].model_copy(update={"effect": links[1].effect})
    judged = first.judgement_set.model_copy(update={"links": [links[0], links[1], flipped]})
    assert not seals_valid([first.model_copy(update={"judgement_set": judged})])
    pack = first.pack.model_copy(update={"hub_direction": "up"})
    swapped = first.model_copy(update={"pack": pack})
    assert not seals_valid([swapped.model_copy(update={"seal_hash": seal_hash(swapped)})])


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
