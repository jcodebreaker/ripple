import hashlib
from datetime import UTC, date, datetime

from ripple_contracts.enums import (
    Direction,
    JudgeConfidence,
    JudgedTiming,
    JudgementFlag,
    Mechanism,
    PackMode,
    Reach,
    SectorCall,
    SectorStrength,
    Strength,
)
from ripple_contracts.judgement import (
    J_MAP_VERSION,
    PACK_RULES_VERSION,
    SCHEMA_VERSION,
    SEAL_GENESIS,
    FreezeManifest,
    JudgedLink,
    JudgedSector,
    JudgeManifest,
    JudgementSet,
    JudgePack,
    LinkJudgement,
    PackEdge,
    PackEvidence,
    SealedJudgement,
    SectorJudgement,
    ShockPassage,
    SignRule,
    judgement_key,
    link_effect,
    neutral_link_effect,
    neutral_link_judgement,
    pack_hash,
    seal_judgement,
    size_label,
    theme_effect,
)
from ripple_contracts.models import Edge, ScenarioSpec
from ripple_contracts.protocols import KnowledgeBase
from ripple_testing.in_memory_kb import InMemoryKB

FAKE_JUDGE_MODEL = "claude-opus-5-5"
FAKE_CREATED_AT = datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
FAKE_COST_USD = 0.55
MAX_EVIDENCE_PER_LINK = 3
FAKE_MANIFEST = JudgeManifest(
    model=FAKE_JUDGE_MODEL,
    effort="medium",
    samples=3,
    batch_size=14,
    max_tokens=12000,
    prompt_sha256=hashlib.sha256(b"fake link judge prompt").hexdigest(),
    schema_version=SCHEMA_VERSION,
    map_version=J_MAP_VERSION,
    pack_rules_version=PACK_RULES_VERSION,
)
FAKE_FREEZE = FreezeManifest(
    registration="fake registration",
    registered_at=FAKE_CREATED_AT,
    judge=FAKE_MANIFEST,
    forms=["8-K", "6-K", "10-Q", "10-K", "20-F"],
    max_doc_chars=12000,
    max_docs=3,
    max_evidence_per_link=MAX_EVIDENCE_PER_LINK,
    seed=20261206,
)

type Reading = tuple[Reach, Direction, Strength, JudgedTiming, JudgeConfidence, Mechanism]

READINGS: tuple[Reading, ...] = (
    (
        Reach.YES,
        Direction.SAME,
        Strength.STRONGER,
        JudgedTiming.SAME_SESSION,
        JudgeConfidence.HIGH,
        Mechanism.DEMAND_VOLUME,
    ),
    (
        Reach.POSSIBLE,
        Direction.UNCLEAR,
        Strength.TYPICAL,
        JudgedTiming.NEXT_SESSION,
        JudgeConfidence.MEDIUM,
        Mechanism.READ_ACROSS,
    ),
    (
        Reach.UNLIKELY,
        Direction.SAME,
        Strength.WEAKER,
        JudgedTiming.GRADUAL,
        JudgeConfidence.MEDIUM,
        Mechanism.SUPPLY_CONSTRAINT,
    ),
    (
        Reach.NO,
        Direction.UNCLEAR,
        Strength.TYPICAL,
        JudgedTiming.GRADUAL,
        JudgeConfidence.HIGH,
        Mechanism.NOT_AFFECTED,
    ),
)


def first_hop_edges(spec: ScenarioSpec) -> list[Edge]:
    hub = spec.shock.target_id
    return sorted((e for e in spec.edges if e.src_id == hub), key=lambda e: e.edge_id)


def _pack_edge(spec: ScenarioSpec, edge: Edge, kb: KnowledgeBase) -> PackEdge:
    rules = {k.id: k.sign for k in spec.registry.link_kinds}
    entities = {n.entity.entity_id: n.entity for n in spec.nodes}
    found = [
        e
        for e in kb.evidence(edge.evidence_ids)
        if e.document.published_at is None or e.document.published_at <= spec.shock.as_of
    ]
    found.sort(key=lambda e: -e.score)
    src, dst = entities[edge.src_id], entities[edge.dst_id]
    return PackEdge(
        edge_id=edge.edge_id,
        src_id=edge.src_id,
        dst_id=edge.dst_id,
        src_name=src.name,
        dst_name=dst.name,
        type=edge.type,
        sign_rule=rules[edge.type],
        exposure_basis=edge.exposure_basis,
        size_label=size_label(edge.exposure_basis, edge.exposure_mean),
        dst_role=dst.role,
        dst_calendar=dst.calendar,
        evidence=[
            PackEvidence(
                evidence_id=e.evidence_id,
                quote=e.claim.quote,
                tier=e.document.tier,
                published_at=e.document.published_at,
                has_value=e.claim.value is not None,
            )
            for e in found[:MAX_EVIDENCE_PER_LINK]
        ],
    )


def fake_pack(
    spec: ScenarioSpec,
    kb: KnowledgeBase | None = None,
    day: date | None = None,
) -> JudgePack:
    source = kb if kb is not None else InMemoryKB()
    hub = next(n.entity for n in spec.nodes if n.entity.entity_id == spec.shock.target_id)
    return JudgePack(
        schema_version=SCHEMA_VERSION,
        map_version=J_MAP_VERSION,
        mode=PackMode.HYPOTHETICAL if day is None else PackMode.HUB_DAY,
        hub_id=hub.entity_id,
        hub_name=hub.name,
        hub_direction=None if day is None else "down",
        shock_class=spec.shock.shock_class,
        baseline_sign=1,
        passages=[
            ShockPassage(passage_id="sp1", text=spec.shock.title),
            ShockPassage(passage_id="sp2", text=spec.shock.question),
        ],
        edges=[_pack_edge(spec, e, source) for e in first_hop_edges(spec)],
        as_of=spec.shock.as_of if day is None else day,
    )


def _reading(edge: PackEdge, reading: Reading) -> LinkJudgement:
    reach, direction, strength, timing, confidence, mechanism = reading
    return LinkJudgement(
        edge_id=edge.edge_id,
        reach=reach,
        direction=direction,
        strength=strength,
        timing=timing,
        confidence=confidence,
        mechanism=mechanism,
        rationale="The shock reaches {dst} through this link.",
        link_evidence_ids=[e.evidence_id for e in edge.evidence],
        passage_ids=["sp1"],
    )


def _ungrounded(edge: PackEdge) -> JudgedLink:
    raw = _reading(edge, READINGS[0]).model_copy(
        update={"strength": Strength.MUCH_STRONGER, "passage_ids": []}
    )
    neutral = neutral_link_judgement(
        edge.edge_id, "The shock passages give no reason to change it."
    )
    return JudgedLink(
        judgement=neutral,
        samples=[raw, raw, raw],
        flags=[JudgementFlag.UNGROUNDED],
        effect=neutral_link_effect(),
    )


def _disputed(edge: PackEdge, rule: SignRule) -> JudgedLink:
    first = _reading(edge, READINGS[1])
    second = first.model_copy(update={"direction": Direction.SAME})
    third = first.model_copy(update={"direction": Direction.OPPOSITE})
    final = first.model_copy(update={"confidence": JudgeConfidence.LOW})
    return JudgedLink(
        judgement=final,
        samples=[first, second, third],
        flags=[JudgementFlag.SAMPLES_DISAGREE],
        effect=link_effect(final, rule, edge.dst_calendar),
    )


def _agreed(edge: PackEdge, rule: SignRule, reading: Reading) -> JudgedLink:
    judgement = _reading(edge, reading)
    return JudgedLink(
        judgement=judgement,
        samples=[judgement, judgement, judgement],
        effect=link_effect(judgement, rule, edge.dst_calendar),
    )


def fake_links(pack: JudgePack) -> list[JudgedLink]:
    links = []
    for i, edge in enumerate(pack.edges):
        rule = edge.sign_rule
        if i == 0:
            links.append(_ungrounded(edge))
        elif i == 1:
            links.append(_disputed(edge, rule))
        else:
            links.append(_agreed(edge, rule, READINGS[i % len(READINGS)]))
    return links


def fake_sector() -> JudgedSector:
    judgement = SectorJudgement(
        call=SectorCall.WITH_HUB,
        strength=SectorStrength.WEAKER,
        confidence=JudgeConfidence.MEDIUM,
        rationale="The wider group is likely to follow {hub}, more mildly.",
        passage_ids=["sp1"],
    )
    return JudgedSector(
        judgement=judgement,
        samples=[judgement, judgement, judgement],
        effect=theme_effect(judgement, 1),
    )


def fake_judgement_set(
    spec: ScenarioSpec,
    kb: KnowledgeBase | None = None,
    manifest: JudgeManifest = FAKE_MANIFEST,
    day: date | None = None,
) -> JudgementSet:
    pack = fake_pack(spec, kb, day)
    digest = pack_hash(pack)
    return JudgementSet(
        key=judgement_key(digest, manifest),
        pack_hash=digest,
        manifest=manifest,
        links=fake_links(pack),
        sector=fake_sector(),
        served_models=[manifest.model],
        created_at=FAKE_CREATED_AT,
        cost_usd=FAKE_COST_USD,
    )


def fake_seal(
    spec: ScenarioSpec, day: date, prev_hash: str = SEAL_GENESIS, kb: KnowledgeBase | None = None
) -> SealedJudgement:
    return seal_judgement(
        pack=fake_pack(spec, kb, day),
        judgement_set=fake_judgement_set(spec, kb, day=day),
        freeze=FAKE_FREEZE,
        model_created_at=FAKE_CREATED_AT,
        sealed_at=FAKE_CREATED_AT,
        prev_hash=prev_hash,
    )
