from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ripple_contracts.enums import JudgementFlag
from ripple_contracts.judgement import (
    BaselineSign,
    LinkEffect,
    SealedJudgement,
    SectorJudgement,
    is_neutral_link,
    recompute_effects,
    theme_effect,
)
from ripple_contracts.models import Edge
from ripple_data.killtest.arms import registry
from ripple_data.killtest.fitting import phi_for
from ripple_data.killtest.models import EDGE_TYPES, DayObs, Fit, FloatArray, Options
from ripple_data.killtest.scenario import arm_points, arm_values, table_points
from ripple_data.killtest.table import param_table
from ripple_engine.backtest import Arm, Points

JUDGED_LINKS = Arm(registry=registry(EDGE_TYPES, 1), channels=("links",))
UNINFORMED = frozenset(
    {
        JudgementFlag.CAUSE_UNKNOWN,
        JudgementFlag.JUDGE_FAILED,
        JudgementFlag.JUDGE_TIMEOUT,
        JudgementFlag.JUDGE_BUDGET,
        JudgementFlag.NO_RECORDING,
    }
)
ARMS = ("B1", "J0", "J", "Jtheta", "Jkappa")

type Mappings = Sequence[Mapping[str, str]]


@dataclass(frozen=True)
class Reading:
    informed: bool
    effects: dict[str, LinkEffect]
    sector: SectorJudgement | None
    baseline: BaselineSign
    theme_mean: float


@dataclass(frozen=True)
class DayArms:
    values: dict[str, FloatArray]
    b1: FloatArray
    links: FloatArray
    judged_edges: list[Edge]
    links_points: tuple[Arm, Points]


def informed(record: SealedJudgement) -> bool:
    documents = any(p.doc_id is not None for p in record.pack.passages)
    return documents and not UNINFORMED & set(record.judgement_set.flags)


def baseline_sign(fit: Fit, hub: str) -> BaselineSign:
    return -1 if phi_for(fit, hub) < 0 else 1


def theme_mean(sector: SectorJudgement | None, baseline: BaselineSign) -> float:
    return 1.0 if sector is None else theme_effect(sector, baseline).mean


def reading(record: SealedJudgement) -> Reading:
    baseline = record.pack.baseline_sign
    if not informed(record):
        return Reading(False, {}, None, baseline, 1.0)
    judged = recompute_effects(record.judgement_set, record.pack)
    effects = {link.judgement.edge_id: link.effect for link in judged.links}
    found = judged.sector
    if found is None:
        return Reading(True, effects, None, baseline, 1.0)
    return Reading(True, effects, found.judgement, baseline, found.effect.mean)


def judged_edge(edge: Edge, effect: LinkEffect) -> Edge:
    update: dict[str, float] = {"p_exists": edge.p_exists * effect.p_reach * effect.gain_mean}
    if effect.p_same is not None:
        update["sign_prior"] = effect.p_same
    return edge.model_copy(update=update)


def judged_edges(edges: Sequence[Edge], hub: str, effects: Mapping[str, LinkEffect]) -> list[Edge]:
    found = []
    for edge in edges:
        effect = effects.get(edge.edge_id)
        if edge.src_id != hub or effect is None or is_neutral_link(effect):
            found.append(edge)
        else:
            found.append(judged_edge(edge, effect))
    return found


def matched_links(edges: Sequence[Edge], hub: str, effects: Mapping[str, LinkEffect]) -> int:
    return sum(1 for e in edges if e.src_id == hub and e.edge_id in effects)


def day_arms(
    day: DayObs, ids: Sequence[str], edges: Sequence[Edge], fit: Fit, found: Reading
) -> DayArms:
    hub = day.hub_day.hub
    table = param_table(fit)
    options = Options(hops=1)
    b1 = arm_values(day, ids, edges, arm_points(table, hub, options)["B1"])[0]
    links = (JUDGED_LINKS, table_points(table, hub, JUDGED_LINKS, options))
    plain = arm_values(day, ids, edges, links)[0]
    changed = judged_edges(edges, hub, found.effects)
    judged = arm_values(day, ids, changed, links)[0]
    m = found.theme_mean
    values = {
        "B1": b1,
        "J0": b1 + plain,
        "J": m * b1 + judged,
        "Jtheta": m * b1,
        "Jkappa": b1 + judged,
    }
    return DayArms(values, b1, judged, changed, links)


def relabelled_links(
    day: DayObs, ids: Sequence[str], arms: DayArms, mappings: Mappings
) -> FloatArray:
    return arm_values(day, ids, arms.judged_edges, arms.links_points, mappings)
