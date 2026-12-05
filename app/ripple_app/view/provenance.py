from typing import Literal

from ripple_app.view.errors import MalformedValueIdError, UnknownValueError
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import (
    Driver,
    EvidenceRef,
    ModelParam,
    NodeSeries,
    ScenarioSpec,
    Snapshot,
    ValueProvenance,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.refs import PolicySlot, SlotRef
from ripple_contracts.value_refs import (
    FINAL,
    BaselineValue,
    DriverValue,
    EffectValue,
    GridIndex,
    McapValue,
    NodeValue,
    ScenarioField,
    ScenarioValue,
    ShareValue,
    SlotValue,
    TotalValue,
    ValueRef,
    parse_value_ref,
)
from ripple_engine.params import dists
from ripple_engine.sensitivity.inputs import value_params

type Unit = Literal["pct", "fraction", "usd"]
type Resolved = tuple[float, Unit, str, list[Driver]]


def _node(snapshot: Snapshot, entity_id: str) -> NodeSeries:
    for node in snapshot.nodes:
        if node.entity_id == entity_id:
            return node
    raise UnknownValueError(f"no company {entity_id} in {snapshot.snapshot_id}")


def _at(series: list[float], index: GridIndex) -> float:
    if index == FINAL:
        return series[-1]
    if index >= len(series):
        raise MalformedValueIdError(f"bad grid index {index}")
    return series[index]


def _series(node: NodeSeries, ref: EffectValue | TotalValue | BaselineValue) -> Resolved:
    series: list[float]
    match ref:
        case EffectValue(quantile=q):
            series = getattr(node.effect, q)
            text = f"Shock effect on {node.short_name}, {q} of runs"
        case TotalValue(quantile=q):
            series = getattr(node.total, q)
            text = f"Total move of {node.short_name} with everyday noise, {q} of runs"
        case BaselineValue():
            series = node.baseline.half_width_80
            text = f"Usual range of {node.short_name}"
    return _at(series, ref.index), "pct", text, list(node.drivers)


def _node_value(node: NodeSeries, ref: NodeValue) -> Resolved:
    match ref:
        case McapValue():
            if node.mcap_usd is None:
                raise MalformedValueIdError(f"no market value for {node.entity_id}")
            return node.mcap_usd, "usd", f"Market value of {node.short_name}", []
        case DriverValue(index=index):
            if index >= len(node.drivers):
                raise MalformedValueIdError(f"no driver {index} for {node.entity_id}")
            driver = node.drivers[index]
            text = f"Share of the move in {node.short_name} explained by: {driver.label}"
            return driver.share, "fraction", text, [driver]
    return _series(node, ref)


def _slot_value(spec: ScenarioSpec, ref: SlotRef) -> Resolved:
    slot_id = str(ref)
    slot = next((s for s in spec.slots if s.slot_id == slot_id), None)
    if slot is None or slot.dist is None:
        raise MalformedValueIdError(f"slot {slot_id} has no number")
    driver = Driver(slot_id=ref, label=slot.label, share=1.0, evidence_ids=list(slot.evidence_ids))
    return dists.mean(slot.dist), "fraction", slot.label, [driver]


def _share(snapshot: Snapshot, ref: ShareValue) -> Resolved:
    for result in snapshot.players:
        for share in result.histogram:
            if result.player.player_id == ref.player_id and share.action_id == ref.action_id:
                text = f"Share of runs in which {result.player.name.lower()} chose: {share.label}"
                driver = Driver(slot_id=PolicySlot(ref.player_id), label=text, share=1.0)
                return share.share, "fraction", text, [driver]
    raise UnknownValueError(f"no share for {ref.player_id}:{ref.action_id}")


def _scenario(snapshot: Snapshot, scenario_id: str, field: ScenarioField) -> Resolved:
    for scenario in snapshot.scenarios:
        if scenario.scenario_id != scenario_id:
            continue
        if field == "hub":
            text = f"Final move of the shocked company in the scenario: {scenario.label}"
            return scenario.hub_p50_final, "pct", text, []
        return scenario.probability, "fraction", scenario.label, []
    raise UnknownValueError(f"no scenario {scenario_id}")


def _resolve(spec: ScenarioSpec, snapshot: Snapshot, ref: ValueRef) -> Resolved:
    match ref:
        case SlotValue(slot=slot):
            return _slot_value(spec, slot)
        case ShareValue():
            return _share(snapshot, ref)
        case ScenarioValue(scenario_id=scenario_id, field=field):
            return _scenario(snapshot, scenario_id, field)
    return _node_value(_node(snapshot, ref.entity_id), ref)


def _refs(kb: KnowledgeBase, drivers: list[Driver]) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    for evidence_id in dict.fromkeys(e for d in drivers for e in d.evidence_ids):
        try:
            found = kb.evidence([evidence_id])
        except NotFoundError:
            continue
        refs.extend(
            EvidenceRef(
                evidence_id=e.evidence_id,
                quote=e.claim.quote,
                url=e.document.url,
                title=e.document.title,
                tier=e.document.tier,
                published_at=e.document.published_at,
            )
            for e in found
        )
    return refs


def _params(spec: ScenarioSpec, snapshot: Snapshot, ref: ValueRef) -> list[ModelParam]:
    if not isinstance(ref, EffectValue | TotalValue):
        return []
    node = _node(snapshot, ref.entity_id)
    table = {p.name: p for p in spec.params}
    names = value_params(spec, node.entity_id, isinstance(ref, TotalValue))
    return [table[n] for n in names]


def provenance(
    spec: ScenarioSpec, snapshot: Snapshot, value_id: str, kb: KnowledgeBase
) -> ValueProvenance:
    ref = parse_value_ref(value_id)
    if ref is None:
        raise MalformedValueIdError(f"value id {value_id!r} is not canonical")
    value, unit, description, drivers = _resolve(spec, snapshot, ref)
    return ValueProvenance(
        value_id=value_id,
        value=value,
        unit=unit,
        description=description,
        drivers=drivers,
        evidence=_refs(kb, drivers),
        params=_params(spec, snapshot, ref),
    )
