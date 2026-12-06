import itertools

import pytest

from ripple_contracts.enums import (
    Direction,
    JudgeConfidence,
    JudgedTiming,
    JudgementFlag,
    Mechanism,
    Reach,
    SectorCall,
    SectorStrength,
    Strength,
)
from ripple_contracts.judgement import LinkJudgement, PackEdge, SectorJudgement
from ripple_research.judge.aggregate import MECHANISM_TEXT, SECTOR_TEXT, aggregate_link
from ripple_research.judge.checks import check_link, check_sector, finish_links
from ripple_research.judge.pack import JudgeInput, entity_names
from ripple_testing import make_spec
from ripple_testing.fake_judgement import fake_pack

SPEC = make_spec()
NAMES = {n.entity.entity_id: entity_names(n.entity) for n in SPEC.nodes}
PACK = fake_pack(SPEC)
META = "nvda>meta:customer"
AMD = "nvda>amd:rival"
HYNIX = "nvda>skhynix:supplier"
META_SUPPLIER = "nvda>meta:supplier"


def judge_input(extra: list[PackEdge] | None = None) -> JudgeInput:
    edges = sorted([*PACK.edges, *(extra or [])], key=lambda e: e.edge_id)
    return JudgeInput(PACK.model_copy(update={"edges": edges}), NAMES)


def edge(edge_id: str, source: JudgeInput | None = None) -> PackEdge:
    return next(e for e in (source or judge_input()).pack.edges if e.edge_id == edge_id)


def supplier_twin() -> PackEdge:
    return edge(META).model_copy(update={"edge_id": META_SUPPLIER, "type": "supplier"})


def reading(edge_id: str, source: JudgeInput | None = None, **update: object) -> LinkJudgement:
    found = edge(edge_id, source)
    base = LinkJudgement(
        edge_id=edge_id,
        reach=Reach.YES,
        direction=Direction.SAME,
        strength=Strength.TYPICAL,
        timing=JudgedTiming.NEXT_SESSION,
        confidence=JudgeConfidence.MEDIUM,
        mechanism=Mechanism.DEMAND_VOLUME,
        rationale=f"{found.dst_name} buys chips from Nvidia, so the news reaches it.",
        link_evidence_ids=[e.evidence_id for e in found.evidence],
        passage_ids=["sp1"],
    )
    return base.model_copy(update=update)


def checked(edge_id: str, updates: list[dict[str, object]]) -> tuple[LinkJudgement, set[str]]:
    source = judge_input()
    samples = [reading(edge_id, source, **u) for u in updates]
    result = finish_links([check_link(edge(edge_id), samples, source)])[0]
    return result.judgement, {str(f) for f in result.flags}


CASES: list[tuple[str, str, list[dict[str, object]], str | None, str, object]] = [
    ("clean", META, [{}, {}, {}], None, "direction", Direction.SAME),
    (
        "invented evidence id",
        META,
        [{"link_evidence_ids": ["clm_invented"]}, {}, {}],
        JudgementFlag.BAD_CITATION,
        "direction",
        Direction.SAME,
    ),
    (
        "invented passage id",
        META,
        [{"passage_ids": ["sp1", "sp99"]}, {}, {}],
        JudgementFlag.BAD_CITATION,
        "passage_ids",
        ["sp1"],
    ),
    (
        "direction split",
        META,
        [{}, {}, {"direction": Direction.OPPOSITE}],
        JudgementFlag.SAMPLES_DISAGREE,
        "confidence",
        JudgeConfidence.LOW,
    ),
    (
        "strength spread",
        META,
        [{"strength": Strength.WEAKER}, {}, {"strength": Strength.STRONGER}],
        JudgementFlag.SAMPLES_DISAGREE,
        "strength",
        Strength.TYPICAL,
    ),
    (
        "no passages",
        META,
        [{"passage_ids": []}] * 3,
        JudgementFlag.UNGROUNDED,
        "direction",
        Direction.UNCLEAR,
    ),
    (
        "neutral reading needs no passages",
        META,
        [{"passage_ids": [], "direction": Direction.UNCLEAR}] * 3,
        None,
        "timing",
        None,
    ),
    (
        "stronger without link evidence",
        META,
        [{"strength": Strength.STRONGER, "link_evidence_ids": []}] * 3,
        JudgementFlag.AMPLIFICATION_UNGROUNDED,
        "strength",
        Strength.TYPICAL,
    ),
    (
        "stronger with link evidence",
        META,
        [{"strength": Strength.STRONGER}] * 3,
        None,
        "strength",
        Strength.STRONGER,
    ),
    (
        "flip without link evidence",
        META,
        [{"direction": Direction.OPPOSITE, "link_evidence_ids": []}] * 3,
        JudgementFlag.FLIP_UNGROUNDED,
        "direction",
        Direction.UNCLEAR,
    ),
    (
        "flip at low confidence",
        META,
        [{"direction": Direction.OPPOSITE, "confidence": JudgeConfidence.LOW}] * 3,
        JudgementFlag.FLIP_UNGROUNDED,
        "direction",
        Direction.UNCLEAR,
    ),
    (
        "rival flip with evidence",
        AMD,
        [{"direction": Direction.OPPOSITE}] * 3,
        None,
        "direction",
        Direction.OPPOSITE,
    ),
    (
        "digits in the sentence",
        META,
        [{"rationale": "Meta spends 40 percent of its budget with Nvidia."}] * 3,
        JudgementFlag.RATIONALE_REPLACED,
        "rationale",
        MECHANISM_TEXT[Mechanism.DEMAND_VOLUME],
    ),
    (
        "names become placeholders",
        META,
        [{"rationale": "Meta buys chips from Nvidia, so the news reaches it."}] * 3,
        None,
        "rationale",
        "{dst} buys chips from {hub}, so the news reaches it.",
    ),
    (
        "names a company off the link",
        META,
        [{"rationale": "Meta could switch to Micron parts if Nvidia stumbles."}] * 3,
        JudgementFlag.NAMES_OTHER_COMPANY,
        "direction",
        Direction.SAME,
    ),
    (
        "same session on a later market",
        HYNIX,
        [{"timing": JudgedTiming.SAME_SESSION}] * 3,
        None,
        "timing",
        JudgedTiming.NEXT_SESSION,
    ),
]


@pytest.mark.parametrize(
    ("edge_id", "updates", "flag", "field", "value"),
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_each_link_check_passes_or_fails_with_its_flag(
    edge_id: str, updates: list[dict[str, object]], flag: str | None, field: str, value: object
) -> None:
    judgement, flags = checked(edge_id, updates)
    assert flags == ({flag} if flag else set())
    assert getattr(judgement, field) == value


@pytest.mark.parametrize(
    ("twin_direction", "flagged"), [(Direction.OPPOSITE, True), (Direction.SAME, False)]
)
def test_two_links_between_one_pair_must_agree_on_direction(
    twin_direction: Direction, flagged: bool
) -> None:
    twin = supplier_twin()
    source = judge_input([twin])
    first = check_link(edge(META, source), [reading(META, source)] * 3, source)
    second_reading = reading(META_SUPPLIER, source, direction=twin_direction)
    second = check_link(twin, [second_reading] * 3, source)
    results = finish_links([first, second])
    assert all((JudgementFlag.PAIR_CONFLICT in r.flags) is flagged for r in results)
    if flagged:
        assert {r.judgement.direction for r in results} == {Direction.UNCLEAR}


def test_the_order_of_the_samples_does_not_change_the_reading() -> None:
    source = judge_input()
    samples = [
        reading(META, source, strength=Strength.STRONGER, confidence=JudgeConfidence.HIGH),
        reading(META, source, direction=Direction.UNCLEAR, timing=JudgedTiming.GRADUAL),
        reading(META, source, reach=Reach.POSSIBLE, mechanism=Mechanism.PRICING),
    ]
    found: set[str] = set()
    for order in itertools.permutations(samples):
        result = finish_links([check_link(edge(META, source), list(order), source)])[0]
        shown = result.model_copy(update={"samples": []})
        found.add(shown.model_dump_json())
    assert len(found) == 1


def test_recentring_moves_a_lopsided_set_and_reclamps_after() -> None:
    source = judge_input()
    edges = source.pack.edges
    weak = [
        check_link(e, [reading(e.edge_id, source, strength=Strength.WEAKER)] * 3, source)
        for e in edges[1:]
    ]
    bare = reading(edges[0].edge_id, source, link_evidence_ids=[])
    results = finish_links([check_link(edges[0], [bare] * 3, source), *weak])
    assert all(r.judgement.strength is Strength.TYPICAL for r in results[1:])
    assert all(JudgementFlag.STRENGTH_RECENTRED in r.flags for r in results[1:])
    assert results[0].judgement.strength is Strength.TYPICAL
    assert JudgementFlag.AMPLIFICATION_UNGROUNDED in results[0].flags


def test_a_balanced_set_is_not_recentred() -> None:
    source = judge_input()
    levels = [Strength.WEAKER, Strength.TYPICAL, Strength.STRONGER, Strength.TYPICAL] * 2
    results = finish_links(
        [
            check_link(e, [reading(e.edge_id, source, strength=s)] * 3, source)
            for e, s in zip(source.pack.edges, levels, strict=True)
        ]
    )
    assert [r.judgement.strength for r in results] == levels
    assert not any(JudgementFlag.STRENGTH_RECENTRED in r.flags for r in results)


def sector(**update: object) -> SectorJudgement:
    base = SectorJudgement(
        call=SectorCall.WITH_HUB,
        strength=SectorStrength.STRONGER,
        confidence=JudgeConfidence.MEDIUM,
        rationale="Chip stocks tend to move with Nvidia on this kind of news.",
        passage_ids=["sp1"],
    )
    return base.model_copy(update=update)


SECTOR_CASES: list[tuple[str, list[dict[str, object]], str | None, SectorCall, bool]] = [
    ("clean", [{}, {}, {}], None, SectorCall.WITH_HUB, True),
    (
        "no passages",
        [{"passage_ids": []}] * 3,
        JudgementFlag.UNGROUNDED,
        SectorCall.WITH_HUB,
        False,
    ),
    (
        "calls split three ways",
        [{}, {"call": SectorCall.AGAINST_HUB}, {"call": SectorCall.NONE}],
        JudgementFlag.SAMPLES_DISAGREE,
        SectorCall.WITH_HUB,
        True,
    ),
    (
        "digits in the sentence",
        [{"rationale": "Chip stocks fell 7 percent with Nvidia."}] * 3,
        JudgementFlag.RATIONALE_REPLACED,
        SectorCall.WITH_HUB,
        True,
    ),
]


@pytest.mark.parametrize(
    ("updates", "flag", "call", "moved"),
    [c[1:] for c in SECTOR_CASES],
    ids=[c[0] for c in SECTOR_CASES],
)
def test_each_sector_check_passes_or_fails_with_its_flag(
    updates: list[dict[str, object]], flag: str | None, call: SectorCall, moved: bool
) -> None:
    result = check_sector([sector(**u) for u in updates], judge_input())
    assert {str(f) for f in result.flags} == ({flag} if flag else set())
    assert result.judgement.call is call
    assert (result.effect.mean != 1.0) is moved
    if flag == JudgementFlag.RATIONALE_REPLACED:
        assert result.judgement.rationale == SECTOR_TEXT
    if flag is None:
        assert "{hub}" in result.judgement.rationale


AGGREGATION: list[
    tuple[str, list[dict[str, object]], tuple[Reach, Direction, Strength, list[str]]]
] = [
    (
        "median of reach is the lower middle",
        [{"reach": Reach.NO}, {"reach": Reach.POSSIBLE}, {"reach": Reach.YES}],
        (Reach.POSSIBLE, Direction.SAME, Strength.TYPICAL, ["sp1"]),
    ),
    (
        "two samples take the lower",
        [{"strength": Strength.STRONGER}, {"strength": Strength.MUCH_STRONGER}],
        (Reach.YES, Direction.SAME, Strength.STRONGER, ["sp1"]),
    ),
    (
        "no majority direction is unclear",
        [{"direction": Direction.SAME}, {"direction": Direction.OPPOSITE}],
        (Reach.YES, Direction.UNCLEAR, Strength.TYPICAL, ["sp1"]),
    ),
    (
        "a passage cited once is dropped",
        [{"passage_ids": ["sp1", "sp2"]}, {}, {}],
        (Reach.YES, Direction.SAME, Strength.TYPICAL, ["sp1"]),
    ),
    (
        "a passage cited twice is kept",
        [{"passage_ids": ["sp1", "sp2"]}, {"passage_ids": ["sp2"]}, {}],
        (Reach.YES, Direction.SAME, Strength.TYPICAL, ["sp1", "sp2"]),
    ),
]


@pytest.mark.parametrize(
    ("updates", "expected"), [c[1:] for c in AGGREGATION], ids=[c[0] for c in AGGREGATION]
)
def test_aggregation_table(
    updates: list[dict[str, object]], expected: tuple[Reach, Direction, Strength, list[str]]
) -> None:
    judgement, _ = aggregate_link([reading(META, None, **u) for u in updates])
    found = (judgement.reach, judgement.direction, judgement.strength, judgement.passage_ids)
    assert found == expected
