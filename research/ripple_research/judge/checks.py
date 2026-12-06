import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from ripple_contracts.enums import (
    Direction,
    JudgeConfidence,
    JudgedTiming,
    JudgementFlag,
    Reach,
    SectorCall,
    SectorStrength,
    Strength,
)
from ripple_contracts.judgement import (
    LINK_NAMES,
    NOT_IMMEDIATE,
    SECTOR_NAMES,
    STRENGTH_ORDER,
    BaselineSign,
    JudgedLink,
    JudgedSector,
    LinkJudgement,
    PackEdge,
    SectorJudgement,
    link_effect,
    neutral_link_judgement,
    rationale_ok,
    rationale_template,
    recentre,
    theme_effect,
)
from ripple_research.judge.aggregate import (
    CONFIDENCE_ORDER,
    MECHANISM_TEXT,
    NO_READING_TEXT,
    SECTOR_TEXT,
    aggregate_link,
    aggregate_sector,
)
from ripple_research.judge.pack import JudgeInput

MIN_NAME_CHARS = 3
NEUTRAL_KEY = (Reach.YES, Direction.UNCLEAR, Strength.TYPICAL)


@dataclass
class Checked:
    edge: PackEdge
    samples: list[LinkJudgement]
    judgement: LinkJudgement
    flags: list[JudgementFlag] = field(default_factory=list)
    reset: bool = False

    def flag(self, flag: JudgementFlag) -> None:
        if flag not in self.flags:
            self.flags.append(flag)


def batch_readings(
    readings: Iterable[LinkJudgement], edge_ids: Iterable[str]
) -> dict[str, LinkJudgement]:
    wanted = set(edge_ids)
    found: dict[str, LinkJudgement] = {}
    for reading in readings:
        if reading.edge_id in wanted:
            found.setdefault(reading.edge_id, reading)
    return found


def cited_link(
    reading: LinkJudgement, evidence_ids: set[str], passage_ids: set[str]
) -> tuple[LinkJudgement, bool]:
    evidence = [i for i in reading.link_evidence_ids if i in evidence_ids]
    passages = [i for i in reading.passage_ids if i in passage_ids]
    changed = evidence != reading.link_evidence_ids or passages != reading.passage_ids
    update = {"link_evidence_ids": evidence, "passage_ids": passages}
    return reading.model_copy(update=update), changed


def cited_sector(reading: SectorJudgement, passage_ids: set[str]) -> tuple[SectorJudgement, bool]:
    passages = [i for i in reading.passage_ids if i in passage_ids]
    return reading.model_copy(update={"passage_ids": passages}), passages != reading.passage_ids


def is_neutral_reading(judgement: LinkJudgement) -> bool:
    return (judgement.reach, judgement.direction, judgement.strength) == NEUTRAL_KEY


def clamp_amplification(checked: Checked) -> None:
    judgement = checked.judgement
    above = STRENGTH_ORDER.index(judgement.strength) > STRENGTH_ORDER.index(Strength.TYPICAL)
    if above and not judgement.link_evidence_ids:
        checked.flag(JudgementFlag.AMPLIFICATION_UNGROUNDED)
        checked.judgement = judgement.model_copy(update={"strength": Strength.TYPICAL})


def ground(checked: Checked) -> None:
    judgement = checked.judgement
    if not judgement.passage_ids:
        if not is_neutral_reading(judgement):
            checked.flag(JudgementFlag.UNGROUNDED)
            checked.reset = True
            checked.judgement = neutral_link_judgement(judgement.edge_id, NO_READING_TEXT)
            return
        checked.judgement = judgement.model_copy(update={"timing": None})
        return
    clamp_amplification(checked)
    judgement = checked.judgement
    if judgement.direction is Direction.UNCLEAR:
        return
    if checked.edge.sign_rule == "same" and judgement.direction is Direction.SAME:
        return
    medium = CONFIDENCE_ORDER.index(JudgeConfidence.MEDIUM)
    confident = CONFIDENCE_ORDER.index(judgement.confidence) >= medium
    if not judgement.link_evidence_ids or not confident:
        checked.flag(JudgementFlag.FLIP_UNGROUNDED)
        checked.judgement = judgement.model_copy(update={"direction": Direction.UNCLEAR})


def mentions(text: str, names: Iterable[str]) -> bool:
    for name in names:
        if len(name) >= MIN_NAME_CHARS and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            return True
    return False


def link_template(
    text: str, edge: PackEdge, hub_id: str, names: Mapping[str, Sequence[str]]
) -> str | None:
    slots = {"hub": names.get(hub_id, ()), "dst": names.get(edge.dst_id, ())}
    template = rationale_template(text, slots)
    return template if rationale_ok(template, LINK_NAMES) else None


def check_rationale(checked: Checked, names: Mapping[str, Sequence[str]], hub_id: str) -> None:
    judgement = checked.judgement
    template = link_template(judgement.rationale, checked.edge, hub_id, names)
    if template is None:
        checked.flag(JudgementFlag.RATIONALE_REPLACED)
        template = MECHANISM_TEXT[judgement.mechanism]
    elif mentions(
        template, [n for k, g in names.items() if k not in (hub_id, checked.edge.dst_id) for n in g]
    ):
        checked.flag(JudgementFlag.NAMES_OTHER_COMPANY)
    checked.judgement = judgement.model_copy(update={"rationale": template})


def clamp_timing(checked: Checked) -> None:
    judgement = checked.judgement
    early = judgement.timing is JudgedTiming.SAME_SESSION
    if early and checked.edge.dst_calendar in NOT_IMMEDIATE:
        checked.judgement = judgement.model_copy(update={"timing": JudgedTiming.NEXT_SESSION})


def pair_conflicts(links: Sequence[Checked]) -> None:
    by_pair: dict[frozenset[str], list[Checked]] = {}
    for item in links:
        by_pair.setdefault(frozenset({item.edge.src_id, item.edge.dst_id}), []).append(item)
    for group in by_pair.values():
        directions = {c.judgement.direction for c in group} - {Direction.UNCLEAR}
        if len(directions) < 2:
            continue
        for item in group:
            item.flag(JudgementFlag.PAIR_CONFLICT)
            item.judgement = item.judgement.model_copy(update={"direction": Direction.UNCLEAR})


def recentre_links(links: Sequence[Checked]) -> None:
    live = [c for c in links if not c.reset]
    shifted = recentre([c.judgement.strength for c in live])
    for item, strength in zip(live, shifted, strict=True):
        if strength is not item.judgement.strength:
            item.flag(JudgementFlag.STRENGTH_RECENTRED)
            item.judgement = item.judgement.model_copy(update={"strength": strength})
        clamp_amplification(item)


def judged(checked: Checked) -> JudgedLink:
    edge = checked.edge
    return JudgedLink(
        judgement=checked.judgement,
        samples=list(checked.samples),
        flags=list(checked.flags),
        effect=link_effect(checked.judgement, edge.sign_rule, edge.dst_calendar),
    )


def unread_link(
    edge: PackEdge, samples: Sequence[LinkJudgement], flag: JudgementFlag
) -> JudgedLink:
    judgement = neutral_link_judgement(edge.edge_id, NO_READING_TEXT)
    return JudgedLink(
        judgement=judgement,
        samples=list(samples),
        flags=[flag],
        effect=link_effect(judgement, edge.sign_rule, edge.dst_calendar),
    )


def check_link(
    edge: PackEdge, samples: Sequence[LinkJudgement], judge_input: JudgeInput
) -> Checked:
    pack = judge_input.pack
    evidence_ids = {e.evidence_id for e in edge.evidence}
    passage_ids = {p.passage_id for p in pack.passages}
    cleaned = [cited_link(s, evidence_ids, passage_ids) for s in samples]
    judgement, disagree = aggregate_link([c for c, _ in cleaned])
    checked = Checked(edge, list(samples), judgement)
    if any(changed for _, changed in cleaned):
        checked.flag(JudgementFlag.BAD_CITATION)
    if disagree:
        checked.flag(JudgementFlag.SAMPLES_DISAGREE)
    ground(checked)
    check_rationale(checked, judge_input.names, pack.hub_id)
    clamp_timing(checked)
    return checked


def finish_links(checked: Sequence[Checked]) -> list[JudgedLink]:
    pair_conflicts([c for c in checked if not c.reset])
    recentre_links(checked)
    return [judged(c) for c in checked]


def neutral_call(baseline: BaselineSign) -> SectorCall:
    return SectorCall.WITH_HUB if baseline == 1 else SectorCall.AGAINST_HUB


def neutral_sector(baseline: BaselineSign) -> SectorJudgement:
    return SectorJudgement(
        call=neutral_call(baseline),
        strength=SectorStrength.TYPICAL,
        confidence=JudgeConfidence.LOW,
        rationale=SECTOR_TEXT,
    )


def sector_template(text: str, judge_input: JudgeInput) -> str | None:
    hub = judge_input.pack.hub_id
    template = rationale_template(text, {"hub": judge_input.names.get(hub, ())})
    return template if rationale_ok(template, SECTOR_NAMES) else None


def check_sector(samples: Sequence[SectorJudgement], judge_input: JudgeInput) -> JudgedSector:
    baseline = judge_input.pack.baseline_sign
    passage_ids = {p.passage_id for p in judge_input.pack.passages}
    cleaned = [cited_sector(s, passage_ids) for s in samples]
    judgement, disagree = aggregate_sector([c for c, _ in cleaned], neutral_call(baseline))
    flags = [JudgementFlag.BAD_CITATION] if any(changed for _, changed in cleaned) else []
    if disagree:
        flags.append(JudgementFlag.SAMPLES_DISAGREE)
    if not judgement.passage_ids and theme_effect(judgement, baseline).mean != 1.0:
        flags.append(JudgementFlag.UNGROUNDED)
        judgement = neutral_sector(baseline)
    template = sector_template(judgement.rationale, judge_input)
    if template is None:
        flags.append(JudgementFlag.RATIONALE_REPLACED)
        template = SECTOR_TEXT
    judgement = judgement.model_copy(update={"rationale": template})
    return JudgedSector(
        judgement=judgement,
        samples=list(samples),
        flags=flags,
        effect=theme_effect(judgement, baseline),
    )
