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
from ripple_contracts.errors import NotFoundError
from ripple_contracts.judgement import (
    JudgedLink,
    JudgedSector,
    LinkEffect,
    LinkJudgement,
    ThemeEffect,
    render_rationale,
)
from ripple_contracts.models import JudgementAdded, Model, RunEvent
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import parse_edge_id


class ReadingView(Model):
    reach: Reach
    direction: Direction
    strength: Strength
    timing: JudgedTiming | None
    confidence: JudgeConfidence
    mechanism: Mechanism


class JudgedLinkView(Model):
    edge_id: str
    src_id: str
    dst_id: str
    reading: ReadingView
    rationale: str
    link_evidence_ids: list[str]
    passage_ids: list[str]
    flags: list[JudgementFlag]
    samples: list[ReadingView]
    effect: LinkEffect


class SectorView(Model):
    call: SectorCall
    strength: SectorStrength
    confidence: JudgeConfidence
    rationale: str
    passage_ids: list[str]
    flags: list[JudgementFlag]
    effect: ThemeEffect


class RunJudgements(Model):
    run_id: str
    available: bool
    judgement_set_key: str | None
    flags: list[JudgementFlag]
    links: list[JudgedLinkView]
    sector: SectorView | None


HIDDEN_REASON = "The model's reason for this reading is not shown."


def shown_rationale(template: str, names: dict[str, str | None]) -> str:
    known = {k: v for k, v in names.items() if v}
    if any("{" + k + "}" in template for k in names if k not in known):
        return HIDDEN_REASON
    text = render_rationale(template, known)
    return HIDDEN_REASON if any(ch.isdigit() for ch in text) else text


def latest_judgement(events: list[RunEvent]) -> JudgementAdded | None:
    found = [e.event for e in events if isinstance(e.event, JudgementAdded)]
    return found[-1] if found else None


def _reading(judgement: LinkJudgement) -> ReadingView:
    return ReadingView(
        reach=judgement.reach,
        direction=judgement.direction,
        strength=judgement.strength,
        timing=judgement.timing,
        confidence=judgement.confidence,
        mechanism=judgement.mechanism,
    )


class Names:
    def __init__(self, kb: KnowledgeBase, run_id: str) -> None:
        self._kb = kb
        try:
            spec = kb.load_spec(run_id)
        except NotFoundError:
            self.hub, self.names = "", {}
            return
        self.hub = spec.shock.target_id
        self.names = {n.entity.entity_id: n.entity.name for n in spec.nodes}

    def name(self, entity_id: str) -> str | None:
        if entity_id in self.names:
            return self.names[entity_id]
        try:
            return self._kb.get_entity(entity_id).name
        except NotFoundError:
            return None


def _link(link: JudgedLink, names: Names) -> JudgedLinkView:
    judgement = link.judgement
    ref = parse_edge_id(judgement.edge_id)
    src, dst = ("", "") if ref is None else (ref.src_id, ref.dst_id)
    words = {"hub": names.name(src), "dst": names.name(dst)}
    return JudgedLinkView(
        edge_id=judgement.edge_id,
        src_id=src,
        dst_id=dst,
        reading=_reading(judgement),
        rationale=shown_rationale(judgement.rationale, words),
        link_evidence_ids=list(judgement.link_evidence_ids),
        passage_ids=list(judgement.passage_ids),
        flags=list(link.flags),
        samples=[_reading(s) for s in link.samples],
        effect=link.effect,
    )


def _sector(sector: JudgedSector, names: Names) -> SectorView:
    judgement = sector.judgement
    return SectorView(
        call=judgement.call,
        strength=judgement.strength,
        confidence=judgement.confidence,
        rationale=shown_rationale(judgement.rationale, {"hub": names.name(names.hub)}),
        passage_ids=list(judgement.passage_ids),
        flags=list(sector.flags),
        effect=sector.effect,
    )


def run_judgements(run_id: str, events: list[RunEvent], kb: KnowledgeBase) -> RunJudgements:
    found = latest_judgement(events)
    if found is None:
        return RunJudgements(
            run_id=run_id, available=False, judgement_set_key=None, flags=[], links=[], sector=None
        )
    names = Names(kb, run_id)
    return RunJudgements(
        run_id=run_id,
        available=True,
        judgement_set_key=found.judgement_set_key,
        flags=list(found.flags),
        links=[_link(link, names) for link in found.links],
        sector=None if found.sector is None else _sector(found.sector, names),
    )
