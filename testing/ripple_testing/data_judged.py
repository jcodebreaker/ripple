from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import numpy as np

from ripple_contracts.enums import (
    Calendar,
    Direction,
    EdgeType,
    ExposureBasis,
    JudgeConfidence,
    JudgedTiming,
    JudgementFlag,
    Mechanism,
    PackMode,
    Reach,
    SectorCall,
    SectorStrength,
    SourceTier,
    Strength,
)
from ripple_contracts.judgement import (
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
    pack_hash,
    seal_judgement,
    theme_effect,
)
from ripple_contracts.models import Edge
from ripple_data.killtest.dataset import Candidate
from ripple_data.killtest.judged_runner import JudgedInputs
from ripple_data.killtest.matched import make_bands, matched_mappings
from ripple_data.killtest.models import DayObs, Fit, HubDay
from ripple_engine import FloatArray
from ripple_testing.data import make_edge
from ripple_testing.fake_judgement import FAKE_MANIFEST

SEALED_AT = datetime(2026, 12, 6, tzinfo=UTC)
HUB = "hub"
N_NAMES = 40
LINKED = 20
PHI = 0.6
KAPPA = 0.8
TRUE_LINK = 1.5
NOISE = 0.35

KIND_RULES: dict[str, SignRule] = {"supplier": "same", "customer": "same", "rival": "from_input"}

type Readings = dict[str, LinkJudgement]


def reading(
    edge_id: str,
    reach: Reach = Reach.YES,
    direction: Direction = Direction.SAME,
    strength: Strength = Strength.TYPICAL,
    confidence: JudgeConfidence = JudgeConfidence.HIGH,
) -> LinkJudgement:
    return LinkJudgement(
        edge_id=edge_id,
        reach=reach,
        direction=direction,
        strength=strength,
        timing=JudgedTiming.SAME_SESSION,
        confidence=confidence,
        mechanism=Mechanism.DEMAND_VOLUME,
        rationale="The filing names this customer as a buyer of the affected product.",
        link_evidence_ids=["ev1"],
        passage_ids=["sp1"],
    )


def sector(
    call: SectorCall, strength: SectorStrength, confidence: JudgeConfidence
) -> SectorJudgement:
    return SectorJudgement(
        call=call,
        strength=strength,
        confidence=confidence,
        rationale="The wider group reads this filing as news for its own demand.",
        passage_ids=["sp1"],
    )


def pack_edge(edge: Edge) -> PackEdge:
    evidence = PackEvidence(
        evidence_id="ev1",
        quote="The company sells this product to the hub.",
        tier=SourceTier.FILING,
        published_at=date(2025, 3, 1),
        has_value=False,
    )
    return PackEdge(
        edge_id=edge.edge_id,
        src_id=edge.src_id,
        dst_id=edge.dst_id,
        src_name=edge.src_id,
        dst_name=edge.dst_id,
        type=edge.type,
        sign_rule=KIND_RULES[edge.type],
        exposure_basis=ExposureBasis.DISCLOSED,
        size_label="disclosed, medium",
        dst_role="test",
        dst_calendar=Calendar.US,
        evidence=[evidence],
    )


def hub_day_pack(
    hub: str,
    day: date,
    edges: Sequence[Edge],
    informed: bool = True,
    baseline: Literal[1, -1] = 1,
) -> JudgePack:
    passage = ShockPassage(
        passage_id="sp1", text="The company said demand fell.", doc_id="d1" if informed else None
    )
    return JudgePack(
        schema_version=FAKE_MANIFEST.schema_version,
        map_version=FAKE_MANIFEST.map_version,
        mode=PackMode.HUB_DAY,
        hub_id=hub,
        hub_name=hub,
        hub_direction="down",
        shock_class=None,
        baseline_sign=baseline,
        passages=[passage],
        edges=sorted((pack_edge(e) for e in edges if e.src_id == hub), key=lambda e: e.edge_id),
        as_of=day,
    )


def judged_set(
    pack: JudgePack,
    readings: Readings,
    found: SectorJudgement | None = None,
    flags: Sequence[JudgementFlag] = (),
    manifest: JudgeManifest = FAKE_MANIFEST,
) -> JudgementSet:
    links = []
    for edge in pack.edges:
        judgement = readings.get(edge.edge_id)
        if judgement is not None:
            effect = link_effect(judgement, edge.sign_rule, edge.dst_calendar)
            links.append(JudgedLink(judgement=judgement, samples=[judgement] * 3, effect=effect))
    digest = pack_hash(pack)
    return JudgementSet(
        key=judgement_key(digest, manifest),
        pack_hash=digest,
        manifest=manifest,
        links=links,
        sector=None
        if found is None
        else JudgedSector(judgement=found, effect=theme_effect(found, pack.baseline_sign)),
        flags=list(flags),
        served_models=[manifest.model],
        created_at=SEALED_AT,
        cost_usd=0.55,
    )


def seal_all(
    items: Sequence[tuple[JudgePack, JudgementSet]], freeze: FreezeManifest
) -> list[SealedJudgement]:
    prev = SEAL_GENESIS
    records = []
    for pack, judged in items:
        record = seal_judgement(pack, judged, freeze, SEALED_AT, SEALED_AT, prev)
        records.append(record)
        prev = record.seal_hash
    return records


def write_seals(directory: Path, records: Sequence[SealedJudgement]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for record in records:
        path = directory / f"{record.day.isoformat()}_{record.hub_id}.json"
        path.write_text(record.model_dump_json(indent=1), "utf-8")


@dataclass(frozen=True)
class ArmWorld:
    inputs: JudgedInputs
    days: list[tuple[Candidate, DayObs]]
    edges: list[Edge]

    def records(
        self, readings: Readings, found: SectorJudgement | None, freeze: FreezeManifest
    ) -> list[tuple[Candidate, SealedJudgement]]:
        packs = [hub_day_pack(HUB, c[2], self.edges) for c, _ in self.days]
        sealed = seal_all([(p, judged_set(p, readings, found)) for p in packs], freeze)
        return [(c, r) for (c, _), r in zip(self.days, sealed, strict=True)]


def _names() -> list[str]:
    return [f"n{i:02d}" for i in range(N_NAMES)]


def world_edges() -> list[Edge]:
    return [
        make_edge(HUB, name, EdgeType.SUPPLIER, 0.2 + 0.01 * k, 0.9)
        for k, name in enumerate(_names()[:LINKED])
    ]


def truth(planted: bool) -> FloatArray:
    signs = np.zeros(N_NAMES)
    if planted:
        signs[: LINKED // 2] = 1.0
        signs[LINKED // 2 : LINKED] = -1.0
    return signs


def arm_world(seed: int, planted: bool, n_days: int = 20, draws: int = 200) -> ArmWorld:
    rng = np.random.default_rng(seed)
    names = _names()
    beta = rng.uniform(0.4, 1.6, N_NAMES)
    signs = truth(planted)
    start = date(2027, 1, 4)
    days = []
    for k in range(n_days):
        day = start + timedelta(days=7 * k)
        move = float(rng.choice([-1.0, 1.0]) * rng.uniform(4.0, 8.0))
        y = beta * PHI * move + signs * TRUE_LINK * move + rng.normal(0, NOISE * abs(move), N_NAMES)
        observed = DayObs(
            hub_day=HubDay(HUB, day, 4.0, move, 0.0),
            names=tuple(names),
            y=y,
            beta_theme=beta,
            theta_target=np.zeros(N_NAMES),
            asian=np.zeros(N_NAMES, dtype=np.bool_),
            hub_name=np.zeros(N_NAMES, dtype=np.bool_),
        )
        days.append(((4.0, HUB, day), observed))
    bands = make_bands(dict(zip(names, beta.tolist(), strict=True)), "2027-01-01")
    found = {c[2]: d for c, d in days}
    fit = Fit(
        kappa={"supplier": KAPPA, "customer": KAPPA, "rival": KAPPA},
        kappa_se={},
        kappa_n={},
        phi={HUB: PHI},
        phi_se={},
        phi_n={},
        phi_pooled=PHI,
        phi_pooled_se=0.0,
    )
    edges = world_edges()
    inputs = JudgedInputs(
        ids=[HUB, *names],
        forward=[c for c, _ in days],
        observe=lambda hub, day, score: found[day],
        edges=lambda day: edges,
        ready=lambda day: True,
        fit=fit,
        mappings=matched_mappings(bands, draws),
    )
    return ArmWorld(inputs, days, edges)


def true_readings(edges: Sequence[Edge]) -> Readings:
    found: Readings = {}
    for k, edge in enumerate(edges):
        direction = Direction.SAME if k < LINKED // 2 else Direction.OPPOSITE
        found[edge.edge_id] = reading(edge.edge_id, direction=direction)
    return found


def random_readings(edges: Sequence[Edge], seed: int) -> Readings:
    rng = np.random.default_rng(seed + 1000)
    found: Readings = {}
    for edge in edges:
        found[edge.edge_id] = reading(
            edge.edge_id,
            reach=list(Reach)[int(rng.integers(len(Reach)))],
            direction=list(Direction)[int(rng.integers(len(Direction)))],
            strength=list(Strength)[int(rng.integers(len(Strength)))],
            confidence=list(JudgeConfidence)[int(rng.integers(len(JudgeConfidence)))],
        )
    return found


def at(body: object, *keys: str) -> object:
    for key in keys:
        if not isinstance(body, dict):
            raise TypeError(f"{key} is read from a {type(body).__name__}")
        body = body[key]
    return body


def number(body: object, *keys: str) -> float:
    value = at(body, *keys)
    if not isinstance(value, int | float):
        raise TypeError(f"{keys} is not a number")
    return float(value)
