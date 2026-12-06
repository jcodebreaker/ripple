from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from ripple_contracts.enums import JudgementFlag
from ripple_contracts.judgement import (
    BaselineSign,
    FreezeManifest,
    JudgedLink,
    SignRule,
    is_neutral_link,
)
from ripple_research.backends.base import LLMBackend
from ripple_research.backends.budget import RunBudget
from ripple_research.clock import Clock
from ripple_research.judge.pack import HubDayFilings, HubDayGraph, JudgeInput, hub_day_input
from ripple_research.judge.probe import clear_day, contaminated, recall_probe
from ripple_research.judge.runner import (
    SCHEMA,
    SERVED_MODEL,
    JudgeConfig,
    JudgeOutcome,
    default_config,
    judge,
    judge_manifest,
)
from ripple_research.judge.schemas import RecallAnswer
from ripple_research.judge.seal import SealError, SealWriter
from ripple_research.judge.tickets import Ticket

type DayMode = Literal["pilot", "gauge"]
LAST_PRE_CUTOFF_DAY = date(2026, 6, 30)
MAX_SAMPLE_FAILURE = 0.05
MAX_GROUNDING_REJECTION = 0.30
MAX_NEUTRAL_INFORMED = 0.90
MIN_DIRECTION_AGREEMENT = 0.70
PILOT_DAY_BUDGET_USD = 1.25
GROUNDING_FLAGS = frozenset(
    {
        JudgementFlag.UNGROUNDED,
        JudgementFlag.AMPLIFICATION_UNGROUNDED,
        JudgementFlag.FLIP_UNGROUNDED,
    }
)


@dataclass(frozen=True)
class DayServices:
    graph: HubDayGraph
    filings: HubDayFilings
    backend: LLMBackend | None
    clock: Clock
    sign_rules: Mapping[str, SignRule]
    baseline_signs: Mapping[str, BaselineSign]
    freeze: FreezeManifest
    model_created_at: datetime | None = None
    config: JudgeConfig = field(default_factory=default_config)


@dataclass(frozen=True)
class DayMetrics:
    name: str
    informed: bool
    calls: int
    sample_failures: int
    links: int
    rejected: int
    neutral: int
    agreeing: int
    compared: int
    cost_usd: float
    flags: list[str]


@dataclass
class DayReport:
    mode: DayMode
    days: list[DayMetrics] = field(default_factory=list)
    contaminated: bool = False
    probed: int = 0

    def rate(self, part: int, whole: int) -> float:
        return part / whole if whole else 0.0

    def defects(self) -> list[str]:
        days, informed = self.days, [d for d in self.days if d.informed]
        found: list[str] = []
        failures = self.rate(sum(d.sample_failures for d in days), sum(d.calls for d in days))
        if failures > MAX_SAMPLE_FAILURE:
            found.append(f"schema or served-model failures in {failures:.0%} of samples")
        rejected = self.rate(sum(d.rejected for d in days), sum(d.links for d in days))
        if rejected > MAX_GROUNDING_REJECTION:
            found.append(f"grounding rejected {rejected:.0%} of links")
        neutral = self.rate(sum(d.neutral for d in informed), sum(d.links for d in informed))
        if neutral > MAX_NEUTRAL_INFORMED:
            found.append(f"{neutral:.0%} of links on informed days were neutral")
        agreement = self.rate(sum(d.agreeing for d in days), sum(d.compared for d in days))
        if any(d.compared for d in days) and agreement < MIN_DIRECTION_AGREEMENT:
            found.append(f"samples agreed on direction for only {agreement:.0%} of links")
        over = [d.name for d in days if d.cost_usd > PILOT_DAY_BUDGET_USD]
        if over:
            found.append("over the judge budget on " + ", ".join(over))
        return found


def _agreeing(link: JudgedLink) -> bool:
    return len({s.direction for s in link.samples}) == 1


def day_metrics(name: str, judge_input: JudgeInput, outcome: JudgeOutcome) -> DayMetrics:
    judged = outcome.judgement_set
    compared = [link for link in judged.links if len(link.samples) >= 2]
    return DayMetrics(
        name=name,
        informed=judge_input.informed,
        calls=outcome.calls,
        sample_failures=sum(outcome.failures.get(k, 0) for k in (SCHEMA, SERVED_MODEL)),
        links=len(judged.links),
        rejected=sum(bool(GROUNDING_FLAGS & set(link.flags)) for link in judged.links),
        neutral=sum(is_neutral_link(link.effect) for link in judged.links),
        agreeing=sum(_agreeing(link) for link in compared),
        compared=len(compared),
        cost_usd=judged.cost_usd,
        flags=[str(f) for f in judged.flags],
    )


def check_days(
    services: DayServices, tickets: Sequence[Ticket], writer: SealWriter, mode: DayMode
) -> None:
    if judge_manifest(services.config) != services.freeze.judge:
        raise SealError("the judge as configured differs from the frozen manifest")
    if mode == "pilot" and any(t.date <= LAST_PRE_CUTOFF_DAY for t in tickets):
        raise SealError("pilot days must fall after the model's knowledge cutoff")
    if mode == "gauge":
        if any(t.date > LAST_PRE_CUTOFF_DAY for t in tickets):
            raise SealError("the contamination gauge takes only days before the cutoff")
        if writer.records():
            raise SealError("the contamination gauge runs once; its directory is not empty")


async def judge_day(services: DayServices, ticket: Ticket) -> tuple[JudgeInput, JudgeOutcome]:
    judge_input = await hub_day_input(
        ticket,
        services.graph,
        services.filings,
        services.sign_rules,
        services.baseline_signs.get(ticket.hub, 1),
    )
    budget = RunBudget(PILOT_DAY_BUDGET_USD)
    outcome = await judge(judge_input, services.backend, services.clock, budget, services.config)
    return judge_input, outcome


async def probe_days(
    services: DayServices, tickets: Sequence[Ticket]
) -> list[tuple[Ticket, RecallAnswer | None]]:
    if services.backend is None:
        return []
    found: list[tuple[Ticket, RecallAnswer | None]] = []
    for ticket in (t for t in tickets if clear_day(t)):
        hub = services.graph.get_entity(ticket.hub)
        answer = await recall_probe(services.backend, ticket, hub.name, services.config)
        found.append((ticket, answer))
    return found


async def run_days(
    services: DayServices,
    tickets: Sequence[Ticket],
    writer: SealWriter,
    mode: DayMode,
    probe: bool = True,
) -> DayReport:
    check_days(services, tickets, writer, mode)
    report = DayReport(mode)
    if mode == "pilot" and probe:
        answers = await probe_days(services, tickets)
        report.probed = len(answers)
        report.contaminated = contaminated(answers)
        if report.contaminated:
            return report
    for ticket in tickets:
        judge_input, outcome = await judge_day(services, ticket)
        writer.write(
            judge_input.pack,
            outcome.judgement_set,
            services.freeze,
            services.model_created_at,
            services.clock.now(),
        )
        report.days.append(day_metrics(ticket.name, judge_input, outcome))
    return report
