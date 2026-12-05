from typing import Literal

from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.models import (
    Driver,
    EvidenceRef,
    NodeSeries,
    ScenarioSpec,
    Snapshot,
    ValueProvenance,
)
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.testing.fake_numbers import dist_mean

type Unit = Literal["pct", "fraction", "usd"]


def _node(snapshot: Snapshot, entity_id: str) -> NodeSeries:
    for node in snapshot.nodes:
        if node.entity_id == entity_id:
            return node
    raise NotFoundError(f"no node {entity_id} in {snapshot.snapshot_id}")


def _at(series: list[float], index: str) -> float:
    if index == "final":
        return series[-1]
    if not index.isdigit() or int(index) >= len(series):
        raise ValidationFailed(f"bad grid index {index}")
    return series[int(index)]


def _node_value(node: NodeSeries, parts: list[str]) -> tuple[float, Unit]:
    effect = node.effect
    quantiles = {
        "p05": effect.p05,
        "p10": effect.p10,
        "p25": effect.p25,
        "p50": effect.p50,
        "p75": effect.p75,
        "p90": effect.p90,
        "p95": effect.p95,
    }
    total = node.total
    totals = {
        "p05": total.p05,
        "p10": total.p10,
        "p50": total.p50,
        "p90": total.p90,
        "p95": total.p95,
    }
    match parts:
        case ["e", q, i] if q in quantiles:
            return _at(quantiles[q], i), "pct"
        case ["t", q, i] if q in totals:
            return _at(totals[q], i), "pct"
        case ["d", k] if k.isdigit() and int(k) < len(node.drivers):
            return node.drivers[int(k)].share, "fraction"
        case ["b", i]:
            return _at(node.baseline.half_width_80, i), "pct"
        case ["mcap"] if node.mcap_usd is not None:
            return node.mcap_usd, "usd"
    raise ValidationFailed(f"cannot resolve {':'.join(parts)} for {node.entity_id}")


def _refs(kb: KnowledgeBase, evidence_ids: list[str]) -> list[EvidenceRef]:
    return [
        EvidenceRef(
            evidence_id=e.evidence_id,
            quote=e.claim.quote,
            url=e.document.url,
            title=e.document.title,
            tier=e.document.tier,
            published_at=e.document.published_at,
        )
        for e in kb.evidence(evidence_ids)
    ]


def _slot_drivers(spec: ScenarioSpec, slot_id: str) -> tuple[float, list[Driver]]:
    slot = next((s for s in spec.slots if s.slot_id == slot_id), None)
    if slot is None or slot.dist is None:
        raise ValidationFailed(f"slot {slot_id} has no distribution")
    driver = Driver(
        slot_id=slot_id, label=slot.label, share=1.0, evidence_ids=list(slot.evidence_ids)
    )
    return dist_mean(slot.dist), [driver]


def _share(snapshot: Snapshot, player_id: str, action_id: str) -> float:
    for result in snapshot.players:
        for share in result.histogram:
            if result.player.player_id == player_id and share.action_id == action_id:
                return share.share
    raise NotFoundError(f"no share for {player_id}:{action_id}")


def _scenario_value(snapshot: Snapshot, scenario_id: str, field: str) -> tuple[float, Unit]:
    for scenario in snapshot.scenarios:
        if scenario.scenario_id == scenario_id:
            if field == "hub":
                return scenario.hub_p50_final, "pct"
            return scenario.probability, "fraction"
    raise NotFoundError(f"no scenario {scenario_id}")


def _node_drivers(node: NodeSeries, parts: list[str]) -> list[Driver]:
    match parts:
        case ["d", k]:
            return [node.drivers[int(k)]]
    return list(node.drivers)


def resolve_value(
    spec: ScenarioSpec, snapshot: Snapshot, value_id: str, kb: KnowledgeBase
) -> ValueProvenance:
    head, _, rest = value_id.partition(":")
    drivers: list[Driver] = []
    unit: Unit = "fraction"
    match head, rest.split(":"):
        case "n", [entity_id, *parts]:
            node = _node(snapshot, entity_id)
            value, unit = _node_value(node, parts)
            drivers = _node_drivers(node, parts)
        case "s", _:
            value, drivers = _slot_drivers(spec, rest)
        case "p", [player_id, action_id]:
            value = _share(snapshot, player_id, action_id)
        case "sc", [scenario_id, ("p" | "hub") as field]:
            value, unit = _scenario_value(snapshot, scenario_id, field)
        case _:
            raise ValidationFailed(f"unknown value id {value_id}")
    evidence_ids = [e for d in drivers for e in d.evidence_ids]
    return ValueProvenance(
        value_id=value_id,
        value=value,
        unit=unit,
        description=f"Fake engine value {value_id}",
        drivers=drivers,
        evidence=_refs(kb, evidence_ids),
        params=[],
    )
