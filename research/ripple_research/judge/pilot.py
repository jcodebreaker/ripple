import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from ripple_contracts.enums import JudgementFlag
from ripple_contracts.judgement import (
    BaselineSign,
    FreezeManifest,
    JudgedLink,
    SignRule,
    is_neutral_link,
    manifest_hash,
)
from ripple_research.backends.base import LLMBackend
from ripple_research.backends.budget import RunBudget
from ripple_research.clock import Clock
from ripple_research.judge.pack import HubDayFilings, HubDayGraph, JudgeInput, hub_day_input
from ripple_research.judge.probe import (
    CONTAMINATION_HITS,
    PROBE_RUN_BUDGET_USD,
    clear_day,
    recall_hits,
    recall_probe,
)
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
from ripple_research.judge.seal import SealError, SealWriter, seal_name
from ripple_research.judge.tickets import Ticket

type DayMode = Literal["pilot", "gauge"]
LAST_PRE_CUTOFF_DAY = date(2026, 6, 30)
MAX_SAMPLE_FAILURE = 0.05
MAX_GROUNDING_REJECTION = 0.30
MAX_NEUTRAL_INFORMED = 0.90
MIN_DIRECTION_AGREEMENT = 0.70
PILOT_DAY_BUDGET_USD = 1.25
RECALL_PROBE_FILE = "judge_recall_probe.json"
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
    hits: int = 0
    probe_cost_usd: float = 0.0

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
    services: DayServices,
    tickets: Sequence[Ticket],
    writer: SealWriter,
    mode: DayMode,
    probe_record: Path | None = None,
) -> None:
    if judge_manifest(services.config) != services.freeze.judge:
        raise SealError("the judge as configured differs from the frozen manifest")
    sealed = [t.name for t in tickets if writer.sealed(seal_name(t.date, t.hub))]
    if sealed:
        raise SealError("already sealed, never judged twice: " + ", ".join(sealed))
    if probe_record is not None and probe_record.exists():
        raise SealError(f"{probe_record.name} exists; the recall probe runs once")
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
    services: DayServices, tickets: Sequence[Ticket], budget: RunBudget
) -> list[tuple[Ticket, RecallAnswer | None]]:
    if services.backend is None:
        return []
    found: list[tuple[Ticket, RecallAnswer | None]] = []
    for ticket in (t for t in tickets if clear_day(t)):
        hub = services.graph.get_entity(ticket.hub)
        answer = await recall_probe(services.backend, ticket, hub.name, services.config, budget)
        found.append((ticket, answer))
    return found


def write_probe_record(path: Path, report: DayReport, services: DayServices) -> None:
    record = {
        "kind": "recall_probe",
        "manifest_sha256": manifest_hash(services.freeze),
        "probed": report.probed,
        "hits": report.hits,
        "contaminated": report.contaminated,
        "probed_at": services.clock.now().isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as handle:
        handle.write(json.dumps(record, indent=1, sort_keys=True) + "\n")


async def probe_pilot(
    services: DayServices, tickets: Sequence[Ticket], report: DayReport, record: Path | None
) -> None:
    budget = RunBudget(PROBE_RUN_BUDGET_USD)
    answers = await probe_days(services, tickets, budget)
    report.probed = len(answers)
    report.hits = recall_hits(answers)
    report.contaminated = report.hits >= CONTAMINATION_HITS
    report.probe_cost_usd = budget.measured_usd
    if record is not None and report.probed:
        write_probe_record(record, report, services)


async def run_days(
    services: DayServices,
    tickets: Sequence[Ticket],
    writer: SealWriter,
    mode: DayMode,
    probe: bool = True,
    probe_record: Path | None = None,
) -> DayReport:
    probing = mode == "pilot" and probe
    check_days(services, tickets, writer, mode, probe_record if probing else None)
    report = DayReport(mode)
    if probing:
        await probe_pilot(services, tickets, report, probe_record)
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
