import math
from typing import Literal

from ripple_contracts.enums import GridKind, IvSource, TimingConfidence
from ripple_contracts.models import (
    Band,
    Baseline,
    Driver,
    GridPoint,
    NodeSeries,
    QuantileSeries,
    ScenarioSpec,
    Slot,
    TextTemplate,
)
from ripple_contracts.refs import ANALOGUES, EdgeSlot
from ripple_contracts.value_refs import SlotValue
from ripple_testing.fake_numbers import NodeFinal

Z80 = 1.2816
Z90 = 1.6449
QUANTILE_RATIOS = (-1.2835, -1.0, -0.5263, 0.0, 0.5263, 1.0, 1.2835)
ARRIVAL_TAU_HOURS = 24.0
FINAL_SESSIONS = 21.0
TRADING_DAYS = 252.0


def rounded(value: float) -> float:
    return round(value, 6)


def elapsed_sessions(point: GridPoint) -> float:
    if point.kind == GridKind.INTRADAY:
        return point.t_hours / 23.5
    return float(point.us_sessions)


def arrival(t_hours: float, onset_hours: float, horizon_hours: float) -> float:
    if t_hours <= onset_hours:
        return 0.0
    full = 1.0 - math.exp(-(horizon_hours - onset_hours) / ARRIVAL_TAU_HOURS)
    return (1.0 - math.exp(-(t_hours - onset_hours) / ARRIVAL_TAU_HOURS)) / full


def half_width(final: float, confidence: float) -> float:
    doubt = 1.0 - confidence
    return 0.05 + 0.2 * doubt + abs(final) * (0.3 + 1.2 * doubt)


def confidence_level(confidence: float) -> Literal[1, 2, 3]:
    if confidence >= 0.75:
        return 3
    if confidence >= 0.45:
        return 2
    return 1


def ranks(finals: list[NodeFinal]) -> dict[str, int]:
    others = sorted(
        (f for f in finals if f.node.hop > 0),
        key=lambda f: (-abs(f.final), f.node.entity.entity_id),
    )
    ordered = {f.node.entity.entity_id: 0 for f in finals if f.node.hop == 0}
    ordered.update({f.node.entity.entity_id: i for i, f in enumerate(others, start=1)})
    return ordered


def _quantiles(p50: list[float], spread: list[float]) -> QuantileSeries:
    columns = [
        [rounded(m + ratio * s) for m, s in zip(p50, spread, strict=True)]
        for ratio in QUANTILE_RATIOS
    ]
    p05, p10, p25, mid, p75, p90, p95 = columns
    return QuantileSeries(p05=p05, p10=p10, p25=p25, p50=mid, p75=p75, p90=p90, p95=p95)


def _texts(
    item: NodeFinal, names: dict[str, str], slots: dict[str, Slot]
) -> tuple[list[Driver], TextTemplate, TextTemplate]:
    short = item.node.entity.short_name
    if item.via is None:
        driver = Driver(slot_id=ANALOGUES, label="Past comparable events", share=1.0)
        why = TextTemplate(text=f"The shock starts at {short}.")
        return [driver], why, TextTemplate(text="What the company says next.")
    ref = EdgeSlot(item.via.ref, "exposure")
    slot = slots[str(ref)]
    parent = names[item.via.src_id]
    driver = Driver(slot_id=ref, label=slot.label, share=1.0, evidence_ids=list(slot.evidence_ids))
    vid = str(SlotValue(ref))
    why = TextTemplate(text=f"Linked to {parent}: {{{{{vid}}}}}.", refs=[vid])
    return [driver], why, TextTemplate(text=f"News that links {short} and {parent}.")


def _baseline(spec: ScenarioSpec, item: NodeFinal) -> Baseline:
    state = item.node.state
    vol_pct = state.implied_vol_annual * 100.0
    proxy = state.iv_source == IvSource.PROXY_EWMA_REALISED
    return Baseline(
        source=state.iv_source,
        label="Usual range (volatility proxy)" if proxy else "Options range",
        implied_vol_annual=state.implied_vol_annual,
        half_width_80=[
            rounded(Z80 * vol_pct * math.sqrt(elapsed_sessions(g) / TRADING_DAYS))
            for g in spec.grid
        ],
    )


def _bands(spec: ScenarioSpec, item: NodeFinal) -> tuple[QuantileSeries, Band]:
    horizon = spec.grid[-1].t_hours
    shape = [arrival(g.t_hours, item.node.onset_hours, horizon) for g in spec.grid]
    width = half_width(item.final, item.confidence)
    p50 = [item.final * s for s in shape]
    spread = [width * s for s in shape]
    idio_pct = item.node.state.idio_vol_daily * 100.0
    noise = [Z80 * idio_pct * math.sqrt(elapsed_sessions(g)) for g in spec.grid]
    combined = [math.hypot(s, n) for s, n in zip(spread, noise, strict=True)]
    wide = [c * Z90 / Z80 for c in combined]
    total = Band(
        p05=[rounded(m - w) for m, w in zip(p50, wide, strict=True)],
        p10=[rounded(m - c) for m, c in zip(p50, combined, strict=True)],
        p50=[rounded(m) for m in p50],
        p90=[rounded(m + c) for m, c in zip(p50, combined, strict=True)],
        p95=[rounded(m + w) for m, w in zip(p50, wide, strict=True)],
    )
    return _quantiles(p50, spread), total


def node_series(
    spec: ScenarioSpec, item: NodeFinal, rank: int, rank_prev: int | None
) -> NodeSeries:
    node, entity = item.node, item.node.entity
    effect, total = _bands(spec, item)
    vol_pct = node.state.implied_vol_annual * 100.0
    width = half_width(item.final, item.confidence)
    names = {n.entity.entity_id: n.entity.short_name for n in spec.nodes}
    drivers, why, watch = _texts(item, names, {s.slot_id: s for s in spec.slots})
    return NodeSeries(
        entity_id=entity.entity_id,
        name=entity.name,
        short_name=entity.short_name,
        ticker=entity.ticker,
        role=entity.role,
        hop=node.hop,
        via_id=node.via_id,
        lag_class=node.lag_class,
        onset_hours=node.onset_hours,
        timing_confidence=TimingConfidence.PRIOR,
        effect=effect,
        total=total,
        baseline=_baseline(spec, item),
        sigma_units_final=rounded(
            item.final / (vol_pct * math.sqrt(FINAL_SESSIONS / TRADING_DAYS))
        ),
        prob_down=rounded(0.5 * math.erfc(item.final * Z80 / width / math.sqrt(2.0))),
        confidence=item.confidence,
        confidence_level=confidence_level(item.confidence),
        mcap_usd=node.state.mcap_usd,
        rank=rank,
        rank_prev=rank_prev,
        drivers=drivers,
        why=why,
        watch=watch,
    )
