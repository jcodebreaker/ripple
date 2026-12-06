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
from ripple_contracts.refs import THEME_GAIN, EdgeField, EdgeSlot
from ripple_engine.errors import InvalidSpecError
from ripple_engine.spec.build import verify_hash, with_hash
from ripple_engine.spec.routes import find_routes, judged_timing

OWNER = AgentRole.LINK_JUDGE.value
JUDGED_N_EFF = 1.0
REACH_LABEL = "Whether this shock reaches {dst} through {src} (model's reading)"
GAIN_LABEL = "How strongly this shock passes from {src} to {dst} (model's reading)"
SIGN_LABEL = "Whether {dst} moves the same way as {src} on this shock (model's reading)"
THEME_LABEL = "Whether the wider group moves with {hub} on this shock (model's reading)"
EDGE_LABELS: dict[EdgeField, tuple[SlotKind, str]] = {
    "reach": (SlotKind.EDGE_REACH, REACH_LABEL),
    "gain": (SlotKind.EDGE_GAIN, GAIN_LABEL),
    "sign": (SlotKind.EDGE_SIGN, SIGN_LABEL),
}


class JudgementMismatchError(InvalidSpecError):
    pass


def _slot(
    slot_id: str,
    kind: SlotKind,
    subject_id: str,
    label: str,
    dist: Dist,
    confidence: JudgeConfidence,
    evidence_ids: list[str],
) -> Slot:
    return Slot(
        slot_id=slot_id,
        kind=kind,
        subject_id=subject_id,
        label=label,
        dist=dist,
        confidence=SLOT_CONFIDENCE[confidence],
        n_eff=JUDGED_N_EFF,
        status=SlotStatus.FILLED,
        evidence_ids=evidence_ids,
        owner=OWNER,
    )


def link_slots(edge: Edge, link: JudgedLink, names: dict[str, str]) -> list[Slot]:
    effect, judgement = link.effect, link.judgement
    found: list[tuple[EdgeField, Dist]] = []
    if effect.p_reach < 1.0:
        found.append(("reach", reach_dist(effect)))
    found.append(("gain", gain_dist(effect)))
    sign = sign_dist(effect)
    if sign is not None:
        found.append(("sign", sign))
    src, dst = names[edge.src_id], names[edge.dst_id]
    slots = []
    for field, dist in found:
        kind, label = EDGE_LABELS[field]
        slots.append(
            _slot(
                str(EdgeSlot(edge.ref, field)),
                kind,
                edge.dst_id,
                label.format(src=src, dst=dst),
                dist,
                judgement.confidence,
                list(judgement.link_evidence_ids),
            )
        )
    return slots


def theme_slot(sector: JudgedSector, hub_id: str, hub_name: str) -> Slot | None:
    if sector.effect.mean == 1.0:
        return None
    return _slot(
        str(THEME_GAIN),
        SlotKind.THEME_GAIN,
        hub_id,
        THEME_LABEL.format(hub=hub_name),
        theme_dist(sector.effect),
        sector.judgement.confidence,
        [],
    )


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
    hub = spec.shock.target_id
    edges = {e.edge_id: e for e in spec.edges if e.src_id == hub}
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    written: list[Slot] = []
    lags: dict[str, LagClass] = {}
    for link in judgement_set.links:
        edge = edges.get(link.judgement.edge_id)
        if edge is None or is_neutral_link(link.effect):
            continue
        written.extend(link_slots(edge, link, names))
        if link.effect.lag_class is not None:
            lags[edge.edge_id] = link.effect.lag_class
    sector = judgement_set.sector
    theme = None if sector is None else theme_slot(sector, hub, names[hub])
    if theme is not None:
        written.append(theme)
    if not written:
        return spec
    version = spec.spec_version + 1
    judged = spec.model_copy(
        update={
            "spec_version": version,
            "spec_id": f"{spec.run_id}:s{version}",
            "slots": _merged(spec, written),
            "nodes": retimed(spec, lags),
            "pipeline_version": JUDGED_PIPELINE_VERSION,
        }
    )
    return with_hash(judged)
