from ripple_contracts.dists import Dist
from ripple_contracts.enums import AgentRole, JudgeConfidence, LagClass, SlotKind, SlotStatus
from ripple_contracts.judgement import (
    J_MAP_VERSION,
    SLOT_CONFIDENCE,
    JudgedLink,
    JudgedSector,
    JudgementSet,
    gain_dist,
    is_neutral_link,
    reach_dist,
    sign_dist,
    theme_dist,
)
from ripple_contracts.models import JUDGED_PIPELINE_VERSION, Edge, ScenarioSpec, Slot, SpecNode
from ripple_contracts.refs import THEME_GAIN, EdgeField, EdgeSlot, parse_edge_id
from ripple_engine.errors import InvalidSpecError
from ripple_engine.spec.build import verify_hash, with_hash
from ripple_engine.spec.routes import find_routes, judged_timing

OWNER = AgentRole.LINK_JUDGE.value
JUDGED_N_EFF = 1.0
EDGE_KINDS: dict[EdgeField, SlotKind] = {
    "reach": SlotKind.EDGE_REACH,
    "gain": SlotKind.EDGE_GAIN,
    "sign": SlotKind.EDGE_SIGN,
}


class JudgementMismatchError(InvalidSpecError):
    pass


def _slot(
    slot_id: str,
    kind: SlotKind,
    subject_id: str,
    dist: Dist,
    confidence: JudgeConfidence,
    evidence_ids: list[str],
) -> Slot:
    return Slot(
        slot_id=slot_id,
        kind=kind,
        subject_id=subject_id,
        label="",
        dist=dist,
        confidence=SLOT_CONFIDENCE[confidence],
        n_eff=JUDGED_N_EFF,
        status=SlotStatus.FILLED,
        evidence_ids=evidence_ids,
        owner=OWNER,
    )


def link_slots(edge: Edge, link: JudgedLink) -> list[Slot]:
    effect, judgement = link.effect, link.judgement
    found: list[tuple[EdgeField, Dist]] = []
    if effect.p_reach < 1.0:
        found.append(("reach", reach_dist(effect)))
    if effect.gain_mean != 1.0:
        found.append(("gain", gain_dist(effect)))
    sign = sign_dist(effect)
    if sign is not None:
        found.append(("sign", sign))
    return [
        _slot(
            str(EdgeSlot(edge.ref, field)),
            EDGE_KINDS[field],
            edge.dst_id,
            dist,
            judgement.confidence,
            list(judgement.link_evidence_ids),
        )
        for field, dist in found
    ]


def theme_slot(sector: JudgedSector, hub_id: str) -> Slot | None:
    if sector.effect.mean == 1.0:
        return None
    return _slot(
        str(THEME_GAIN),
        SlotKind.THEME_GAIN,
        hub_id,
        theme_dist(sector.effect),
        sector.judgement.confidence,
        [],
    )


def judged_edge(spec: ScenarioSpec, edge_id: str) -> Edge | None:
    hub = spec.shock.target_id
    ref = parse_edge_id(edge_id)
    if ref is None or ref.src_id != hub:
        raise JudgementMismatchError(f"the judged link {edge_id} does not start at {hub}")
    return next((e for e in spec.edges if e.edge_id == edge_id), None)


def _check(spec: ScenarioSpec, judgement_set: JudgementSet) -> None:
    found = judgement_set.manifest.map_version
    if found != J_MAP_VERSION:
        raise JudgementMismatchError(f"judgement map {found} is not this engine's {J_MAP_VERSION}")
    if spec.pipeline_version == JUDGED_PIPELINE_VERSION:
        raise JudgementMismatchError(f"spec {spec.spec_id} already carries a judgement")


def retimed(spec: ScenarioSpec, lags: dict[str, LagClass]) -> list[SpecNode]:
    hub = spec.shock.target_id
    routes = find_routes(hub, list(spec.edges), {n.entity.entity_id for n in spec.nodes})
    nodes = []
    for node in spec.nodes:
        route = routes.get(node.entity.entity_id)
        via = None if route is None or node.hop != 1 else route.via
        if via is None or via.src_id != hub or via.edge_id not in lags:
            nodes.append(node)
            continue
        lag, onset = judged_timing(node.entity, lags[via.edge_id])
        nodes.append(node.model_copy(update={"lag_class": lag, "onset_hours": onset}))
    return nodes


def _merged(spec: ScenarioSpec, written: list[Slot]) -> list[Slot]:
    by_id = {s.slot_id: s for s in written}
    kept = [by_id.pop(s.slot_id, s) for s in spec.slots]
    return kept + sorted(by_id.values(), key=lambda s: s.slot_id)


def apply_judgements(spec: ScenarioSpec, judgement_set: JudgementSet) -> ScenarioSpec:
    verify_hash(spec)
    _check(spec, judgement_set)
    written: list[Slot] = []
    lags: dict[str, LagClass] = {}
    for link in judgement_set.links:
        edge = judged_edge(spec, link.judgement.edge_id)
        if edge is None or is_neutral_link(link.effect):
            continue
        written.extend(link_slots(edge, link))
        if link.effect.lag_class is not None:
            lags[edge.edge_id] = link.effect.lag_class
    sector = judgement_set.sector
    theme = None if sector is None else theme_slot(sector, spec.shock.target_id)
    if theme is not None:
        written.append(theme)
    nodes = retimed(spec, lags)
    if not written and nodes == spec.nodes:
        return spec
    version = spec.spec_version + 1
    judged = spec.model_copy(
        update={
            "spec_version": version,
            "spec_id": f"{spec.run_id}:s{version}",
            "slots": _merged(spec, written),
            "nodes": nodes,
            "pipeline_version": JUDGED_PIPELINE_VERSION,
        }
    )
    return with_hash(judged)
