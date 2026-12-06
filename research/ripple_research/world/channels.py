import hashlib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from importlib import resources
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from ripple_contracts.enums import AgentRole, AliasKind, SlotKind, SourceTier
from ripple_contracts.evidence import normalise
from ripple_contracts.names import AliasEntry, resolve_mentions
from ripple_contracts.protocols import ProfileStore
from ripple_contracts.world import (
    QUOTE_MAX_WORDS,
    CatalogueKind,
    CatalogueRow,
    Channel,
    ChannelJudgement,
    ChannelReach,
    NotedChannel,
    Region,
    WorldEvent,
    WorldModel,
    latest_date,
    neutral_judgement,
    rationale_ok,
    sorted_unique,
)
from ripple_research.agents.runner import AgentTask, run_agent
from ripple_research.agents.tools import WebSearchInput
from ripple_research.backends.base import CallRequest, ToolOutcome, ToolSpec
from ripple_research.backends.budget import AgentLimits
from ripple_research.concurrency import Job, run_together
from ripple_research.profile.facts import QUARTERLY_SCOPE
from ripple_research.roles import REQUEST_MAX_TOKENS, SONNET, Effort
from ripple_research.schemas import Output
from ripple_research.search.agent_search import AgentSearch, SearchScope
from ripple_research.state.context import RunContext
from ripple_research.text.names import context_window
from ripple_research.verify.as_of import AsOfCut, close_of
from ripple_research.verify.quotes import locate_quote
from ripple_research.world.sources import (
    PageReader,
    WorldSearchService,
    search_domains,
    url_echoes,
    world_tier,
    world_tier_problem,
)

EVIDENCE_PREFIX = "wclm_"
EVIDENCE_DIGEST_CHARS = 16
PASSAGE_CHARS = 600
MAX_PAGE_READS = 15
MAX_CLAIMS = 6
MAX_FACTS = 3
MAX_NOTED = 2
MAX_LABEL_CHARS = 120
HEADER_CHARS = 3000
NEAR_CHARS = 600
MIN_TICKER_CHARS = 3
MAX_NOW_ITEMS = 4
SCOUT_LOOKBACK_DAYS = 30
LARGE_SHARE = 0.25
MEDIUM_SHARE = 0.10
PROMPTS = frozenset(
    {"world_scout", "world_channel", "world_channel_judge", "world_channel_judge_user"}
)

type Applies = Literal["yes", "no", "unclear"]
type Move = Literal["up", "down", "unclear"]


class WorldRole(StrEnum):
    EVENT_SCOUT = "event_scout"
    ENERGY_SHIPPING = "energy_shipping"
    RATES_FX_RISK = "rates_fx_risk"
    TRADE_CONTROLS = "trade_controls"
    REGIONAL_INPUTS = "regional_inputs"


class Why(StrEnum):
    SUPPLY_DISRUPTION = "supply_disruption"
    DEMAND_DROP = "demand_drop"
    RISK_AVERSION = "risk_aversion"
    SAFE_HAVEN = "safe_haven"
    POLICY_RESPONSE = "policy_response"
    TRADE_BARRIER = "trade_barrier"
    REROUTING = "rerouting"
    SANCTIONS = "sanctions"
    EXPORT_CONTROLS = "export_controls"
    INPUT_COSTS = "input_costs"
    OTHER = "other"


class FactKind(StrEnum):
    SANCTIONS_LISTED = "sanctions_listed"
    EXPORT_CONTROLLED = "export_controlled"
    INPUT_COST = "input_cost"
    REGIONAL_REVENUE = "regional_revenue"


class ShareCategory(StrEnum):
    LARGE = "large"
    MEDIUM = "medium"
    SMALL = "small"


@dataclass(frozen=True)
class WorldRoleConfig:
    role: WorldRole
    focus: str
    channels: tuple[Channel, ...]
    tiers: tuple[SourceTier, ...]
    prompt: str
    lookback_days: int | None
    model: str = SONNET
    effort: Effort = "medium"
    max_searches: int = 3
    max_tool_calls: int = 4
    deadline_s: float = 60.0
    max_output_tokens: int = 24_000
    cost_budget_usd: float = 0.40


SOURCED = (SourceTier.FILING, SourceTier.OFFICIAL)
WORLD_ROLES: Mapping[WorldRole, WorldRoleConfig] = {
    WorldRole.EVENT_SCOUT: WorldRoleConfig(
        WorldRole.EVENT_SCOUT,
        "the current state of the situation: what has happened and what officials have said",
        (),
        (SourceTier.OFFICIAL, SourceTier.NEWS),
        "world_scout",
        SCOUT_LOOKBACK_DAYS,
    ),
    WorldRole.ENERGY_SHIPPING: WorldRoleConfig(
        WorldRole.ENERGY_SHIPPING,
        "energy, shipping and commodity supply",
        (
            Channel.OIL,
            Channel.NATURAL_GAS,
            Channel.SHIPPING,
            Channel.GRAINS,
            Channel.INDUSTRIAL_METALS,
        ),
        SOURCED,
        "world_channel",
        None,
    ),
    WorldRole.RATES_FX_RISK: WorldRoleConfig(
        WorldRole.RATES_FX_RISK,
        "interest rates, the dollar, havens, credit, defence and risk appetite",
        (
            Channel.RATES,
            Channel.DOLLAR,
            Channel.GOLD_HAVEN,
            Channel.EQUITY_RISK,
            Channel.CREDIT,
            Channel.DEFENCE,
        ),
        SOURCED,
        "world_channel",
        None,
    ),
    WorldRole.TRADE_CONTROLS: WorldRoleConfig(
        WorldRole.TRADE_CONTROLS,
        "trade, sanctions and export controls",
        (Channel.CHIPS, Channel.CHINA_EQUITY, Channel.EMERGING),
        SOURCED,
        "world_channel",
        None,
    ),
    WorldRole.REGIONAL_INPUTS: WorldRoleConfig(
        WorldRole.REGIONAL_INPUTS,
        "companies' reliance on inputs such as fuel and energy that the event touches",
        (),
        SOURCED,
        "world_channel",
        None,
    ),
}
RESEARCHERS: tuple[WorldRole, ...] = (
    WorldRole.ENERGY_SHIPPING,
    WorldRole.RATES_FX_RISK,
    WorldRole.TRADE_CONTROLS,
    WorldRole.REGIONAL_INPUTS,
)
ROLE_ORDER: tuple[WorldRole, ...] = (WorldRole.EVENT_SCOUT, *RESEARCHERS)
CHANNEL_ROLE: Mapping[Channel, WorldRole] = {
    c: r for r in RESEARCHERS for c in WORLD_ROLES[r].channels
}
NEAR_KINDS = frozenset({FactKind.SANCTIONS_LISTED, FactKind.EXPORT_CONTROLLED})
FACT_KINDS: Mapping[WorldRole, frozenset[FactKind]] = {
    WorldRole.TRADE_CONTROLS: frozenset({FactKind.SANCTIONS_LISTED, FactKind.EXPORT_CONTROLLED}),
    WorldRole.REGIONAL_INPUTS: frozenset({FactKind.INPUT_COST}),
}
REGION_CODES: Mapping[Region, tuple[str, ...]] = {
    Region.LEVANT: ("israel",),
    Region.BLACK_SEA: ("europe",),
    Region.EASTERN_EUROPE: ("europe",),
    Region.WESTERN_EUROPE: ("europe", "ireland", "netherlands"),
    Region.TAIWAN_STRAIT: ("asia_pacific", "china", "hong_kong", "taiwan"),
    Region.SOUTH_CHINA_SEA: ("asia_pacific", "china", "hong_kong", "singapore", "taiwan"),
    Region.KOREAN_PENINSULA: ("asia_pacific", "korea"),
    Region.EAST_ASIA: ("asia_pacific", "china", "hong_kong", "japan", "korea", "taiwan"),
    Region.SOUTH_ASIA: ("asia_pacific", "india"),
}
EUROPEAN_ACTORS = frozenset(
    [
        "AT",
        "BE",
        "BG",
        "BY",
        "CH",
        "CY",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GB",
        "GR",
        "HR",
        "HU",
        "IS",
        "IT",
        "LT",
        "LU",
        "LV",
        "MD",
        "MT",
        "NO",
        "PL",
        "PT",
        "RO",
        "RS",
        "RU",
        "SE",
        "SI",
        "SK",
        "UA",
    ]
)
ACTOR_CODES: Mapping[str, tuple[str, ...]] = {
    "CN": ("china",),
    "HK": ("hong_kong",),
    "IE": ("europe", "ireland"),
    "IL": ("israel",),
    "IN": ("india",),
    "JP": ("japan",),
    "KR": ("korea",),
    "NL": ("europe", "netherlands"),
    "SG": ("singapore",),
    "TW": ("taiwan",),
    **dict.fromkeys(EUROPEAN_ACTORS, ("europe",)),
}


class ChannelClaimOut(Output):
    channel: Channel
    applies: Applies
    direction: Move
    why: Why
    url: str
    quote: str


class FactOut(Output):
    target_id: str
    kind: Literal["sanctions_listed", "export_controlled", "input_cost"]
    url: str
    quote: str


class NotedOut(Output):
    label: str
    url: str
    quote: str


class ResearcherOutput(Output):
    claims: list[ChannelClaimOut]
    facts: list[FactOut]
    noted: list[NotedOut]


class NowItemOut(Output):
    url: str
    quote: str


class ScoutOutput(Output):
    items: list[NowItemOut]


class WorldEvidence(WorldModel):
    evidence_id: str
    url: str
    tier: SourceTier
    published_at: date | None
    quote: str
    passage: str

    @model_validator(mode="after")
    def _tier(self) -> "WorldEvidence":
        problem = world_tier_problem(self.tier)
        if problem is not None:
            raise ValueError(problem)
        return self


class ChannelFinding(WorldModel):
    channel: Channel
    role: WorldRole
    applies: Applies
    direction: Move
    whys: list[Why] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "ChannelFinding":
        if not sorted_unique(self.evidence_ids) or not sorted_unique(self.whys):
            raise ValueError("evidence ids and reasons must be sorted and unique")
        uncited = (self.applies, self.direction, self.whys) == ("unclear", "unclear", [])
        if not self.evidence_ids and not uncited:
            raise ValueError("a channel without a verified quote is unclear")
        return self

    @property
    def cited(self) -> bool:
        return bool(self.evidence_ids)


class ExposureFact(WorldModel):
    target_id: str
    kind: FactKind
    region: str | None = None
    share: ShareCategory | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class Refusal(WorldModel):
    role: WorldRole
    url: str
    reason: str


class WorldResearch(WorldModel):
    event_id: str
    as_of: date
    evidence: list[WorldEvidence]
    channels: list[ChannelFinding]
    facts: list[ExposureFact]
    noted: list[NotedChannel]
    now_evidence_ids: list[str]
    refusals: list[Refusal]
    searches: int = Field(ge=0)

    @model_validator(mode="after")
    def _checked(self) -> "WorldResearch":
        ids = [e.evidence_id for e in self.evidence]
        if not sorted_unique(ids):
            raise ValueError("evidence must be sorted by id and unique")
        if [f.channel.value for f in self.channels] != sorted(c.value for c in Channel):
            raise ValueError("one finding per channel, sorted")
        known = set(ids)
        cited = [i for f in self.channels for i in f.evidence_ids]
        cited += [
            i for f in self.facts for i in f.evidence_ids if f.kind != FactKind.REGIONAL_REVENUE
        ]
        cited += [i for n in self.noted for i in n.evidence_ids] + self.now_evidence_ids
        if not set(cited) <= known:
            raise ValueError("every cited id must be verified evidence")
        latest = latest_date(self)
        if latest is not None and latest > self.as_of:
            raise ValueError("no evidence may be dated after the as-of day")
        return self

    def finding(self, channel: Channel) -> ChannelFinding:
        return next(f for f in self.channels if f.channel == channel)


@dataclass(frozen=True)
class Checked:
    evidence: WorldEvidence | None
    reason: str | None


def evidence_id(url: str, quote: str) -> str:
    digest = hashlib.sha256(f"{url}\n{normalise(quote)}".encode()).hexdigest()
    return EVIDENCE_PREFIX + digest[:EVIDENCE_DIGEST_CHARS]


@dataclass(frozen=True)
class FactSubject:
    target_id: str
    name: str
    symbol: str
    near: bool

    def aliases(self) -> list[AliasEntry]:
        named = [(self.name, AliasKind.LEGAL)]
        if self.symbol.isalpha() and len(self.symbol) >= MIN_TICKER_CHARS:
            named.append((self.symbol, AliasKind.TICKER))
        return [
            AliasEntry(text=t, entity_id=self.target_id, alias_kind=k, source="seed")
            for t, k in named
        ]

    def named_in(self, text: str) -> bool:
        return any(m.entity_id == self.target_id for m in resolve_mentions(text, self.aliases()))

    def problem(self, text: str, span: tuple[int, int], tier: SourceTier) -> str | None:
        if tier is SourceTier.FILING and not self.named_in(text[:HEADER_CHARS]):
            return f"{self.name} is not the filer named in the filing's cover"
        start, end = context_window(text, span, NEAR_CHARS)
        if (self.near or tier is not SourceTier.FILING) and not self.named_in(text[start:end]):
            return f"{self.name} is not named near the quote"
        return None


class WorldVerifier:
    def __init__(self, reader: PageReader, cut: AsOfCut, max_pages: int = MAX_PAGE_READS) -> None:
        self._reader = reader
        self._cut = cut
        self._left = max_pages
        self._pages: dict[str, tuple[str, date | None] | None] = {}

    async def _page(self, url: str, tier: SourceTier) -> tuple[str, date | None] | str:
        if url not in self._pages:
            if self._left <= 0:
                return "the run's page-read limit is reached"
            self._left -= 1
            page = await self._reader.read(url)
            same = page is not None and (page.url == url or world_tier(page.url) is tier)
            ok = page is not None and same and bool(page.text.strip())
            self._pages[url] = (page.text, page.published_at) if page and ok else None
        found = self._pages[url]
        return "the page could not be read from the requested source" if found is None else found

    def _date_problem(self, published: date | None, oldest: date | None) -> str | None:
        if published is None and self._cut.strict:
            return "the page has no date and the question is as of an earlier day"
        if published is None:
            return None
        if not self._cut.admits_moment(published):
            return f"the page is dated after the as-of moment of {self._cut.as_of}"
        if oldest is not None and published < oldest:
            return f"the page is dated before {oldest}, outside the look-back"
        return None

    def _quote_problem(self, url: str, quote: str) -> str | None:
        if len(quote.split()) > QUOTE_MAX_WORDS:
            return "a quote has at most twenty-five words"
        if url_echoes(url, quote):
            return "the quote repeats text from its own URL"
        return None

    async def check(
        self,
        url: str,
        quote: str,
        tiers: Collection[SourceTier],
        *,
        subject: FactSubject | None = None,
        oldest: date | None = None,
    ) -> Checked:
        tier = world_tier(url)
        if tier is None or tier not in tiers:
            return Checked(None, "the source is not on this role's source list")
        wrong = self._quote_problem(url, quote)
        if wrong is not None:
            return Checked(None, wrong)
        page = await self._page(url, tier)
        if isinstance(page, str):
            return Checked(None, page)
        text, published = page
        late = self._date_problem(published, oldest)
        if late is not None:
            return Checked(None, late)
        located = locate_quote(text, quote)
        if located.span is None or located.reason is not None:
            return Checked(None, located.reason or "quote not found in the page")
        unnamed = None if subject is None else subject.problem(text, located.span, tier)
        if unnamed is not None:
            return Checked(None, unnamed)
        start, end = context_window(text, located.span, PASSAGE_CHARS)
        evidence = WorldEvidence(
            evidence_id=evidence_id(url, quote),
            url=url,
            tier=tier,
            published_at=published,
            quote=text[located.span[0] : located.span[1]],
            passage=" ".join(text[start:end].split()),
        )
        return Checked(evidence, None)


class WorldTools:
    SPEC = ToolSpec(
        "web_search",
        "Search the web with one to three short keyword queries. Results are leads limited to "
        "official sources, SEC filings and named news wires, as allowed for your role.",
        WebSearchInput,
    )

    def __init__(self, web: AgentSearch) -> None:
        self._web = web

    def specs(self) -> list[ToolSpec]:
        return [self.SPEC]

    async def execute(self, name: str, arguments: dict[str, object]) -> ToolOutcome:
        if name != self.SPEC.name:
            return ToolOutcome(f"Unknown tool {name}.", False, True)
        try:
            parsed = WebSearchInput.model_validate(arguments)
        except ValidationError:
            return ToolOutcome("The input for web_search does not fit its schema.", False, True)
        return await self._web.run(parsed.queries)


def load_world_prompt(name: str) -> str:
    if name not in PROMPTS:
        raise KeyError(name)
    return resources.files("ripple_research").joinpath("prompts", f"{name}.md").read_text("utf-8")


def role_limits(config: WorldRoleConfig) -> AgentLimits:
    return AgentLimits(
        max_tool_calls=config.max_tool_calls,
        deadline_s=config.deadline_s,
        max_output_tokens=config.max_output_tokens,
        cost_budget_usd=config.cost_budget_usd,
    )


def research_budget_usd() -> float:
    return sum(c.cost_budget_usd for c in WORLD_ROLES.values())


def role_brief(config: WorldRoleConfig, event: WorldEvent, targets: Sequence[CatalogueRow]) -> str:
    versions = "\n".join(
        f"- {v.version_id}: {v.name}; "
        + ", ".join(f"{k} {v.features[k]}" for k in sorted(v.features))
        for v in event.versions
    )
    lines = [
        f"Event: {event.title} ({event.event_type}); actors {', '.join(event.actors)}; "
        f"region {event.region}",
        f"Question: {event.question}",
        f"As of: {event.as_of} (sources published later are refused)",
        f"Your focus: {config.focus}",
        f"Versions:\n{versions}",
    ]
    if config.channels:
        lines.append("Your channels: " + ", ".join(c.value for c in config.channels))
    kinds = FACT_KINDS.get(config.role)
    if kinds:
        stocks = [t for t in targets if t.kind is CatalogueKind.STOCK]
        rows = "\n".join(f"- {t.target_id}: {t.name}" for t in stocks) or "- none"
        lines.append("Fact kinds: " + ", ".join(sorted(k.value for k in kinds)))
        lines.append(f"Companies you may name in facts:\n{rows}")
    sources = ", ".join(search_domains(config.tiers))
    lines.append(f"Sources you may cite: {sources}")
    return "\n\n".join(lines)


@dataclass(frozen=True)
class WorldSources:
    pages: PageReader
    search: WorldSearchService | None = None
    profiles: ProfileStore | None = None
    profile_ids: Mapping[str, str] = field(default_factory=dict)
    targets: Sequence[CatalogueRow] = ()


@dataclass(frozen=True)
class RoleResult:
    role: WorldRole
    output: ScoutOutput | ResearcherOutput | None
    searches: int


def agent_role(role: WorldRole) -> AgentRole:
    if role is WorldRole.EVENT_SCOUT:
        return AgentRole.EVENT_SCOUT
    return AgentRole.CHANNEL_RESEARCHER


def _scope(config: WorldRoleConfig, event: WorldEvent, cut: AsOfCut) -> SearchScope:
    lookback = config.lookback_days
    return SearchScope(
        objective=f"{event.title}: {config.focus}",
        include_domains=search_domains(config.tiers),
        after_date=None if lookback is None else cut.as_of - timedelta(days=lookback),
        published_before=cut.as_of,
        strict=cut.strict,
    )


async def run_role(
    context: RunContext,
    event: WorldEvent,
    sources: WorldSources,
    search: WorldSearchService | None,
    cut: AsOfCut,
    role: WorldRole,
) -> RoleResult:
    config = WORLD_ROLES[role]
    limit = min(config.max_searches, context.settings.max_searches_per_agent)
    tools = None
    if search is not None and limit > 0:
        tools = WorldTools(AgentSearch(search, _scope(config, event, cut), limit))
    output_type: type[BaseModel] = (
        ScoutOutput if role is WorldRole.EVENT_SCOUT else ResearcherOutput
    )
    task = AgentTask(agent_role(role), 1, role.value, ())
    request: CallRequest[BaseModel] = CallRequest(
        key=task.key,
        role=task.role,
        model=config.model,
        effort=config.effort,
        system=load_world_prompt(config.prompt),
        user=role_brief(config, event, sources.targets),
        output_type=output_type,
        limits=role_limits(config),
        max_tokens=REQUEST_MAX_TOKENS,
        tools=tools,
        run_budget=context.budget,
    )
    result = await run_agent(context, task, request)
    if result is None:
        return RoleResult(role, None, 0)
    output = result.output
    kept = output if isinstance(output, ScoutOutput | ResearcherOutput) else None
    return RoleResult(role, kept, result.searches)


def _agreed[T: str](values: Sequence[T], unclear: T) -> T:
    known = {v for v in values if v != unclear}
    return known.pop() if len(known) == 1 else unclear


def channel_finding(
    channel: Channel, claims: Sequence[tuple[ChannelClaimOut, str]]
) -> ChannelFinding:
    role = CHANNEL_ROLE[channel]
    if not claims:
        return ChannelFinding(channel=channel, role=role, applies="unclear", direction="unclear")
    applies = _agreed([c.applies for c, _ in claims], "unclear")
    moves = [c.direction for c, _ in claims if c.applies == "yes"]
    return ChannelFinding(
        channel=channel,
        role=role,
        applies=applies,
        direction=_agreed(moves, "unclear") if applies == "yes" else "unclear",
        whys=sorted({c.why for c, _ in claims}),
        evidence_ids=sorted({i for _, i in claims}),
    )


def guard_judgement(
    judgement: ChannelJudgement, cited_ids: Collection[str], default_reach: ChannelReach
) -> ChannelJudgement:
    kept = sorted(set(judgement.evidence_ids) & set(cited_ids))
    if not kept:
        return neutral_judgement(judgement.version_id, judgement.channel, default_reach)
    return judgement.model_copy(update={"evidence_ids": kept})


def share_category(share: float) -> ShareCategory:
    if share >= LARGE_SHARE:
        return ShareCategory.LARGE
    return ShareCategory.MEDIUM if share >= MEDIUM_SHARE else ShareCategory.SMALL


def event_region_codes(event: WorldEvent) -> frozenset[str]:
    actors = {code for a in event.actors for code in ACTOR_CODES.get(a, ())}
    return frozenset(REGION_CODES.get(event.region, ())) | actors


def regional_facts(
    profiles: ProfileStore, profile_ids: Mapping[str, str], event: WorldEvent
) -> list[ExposureFact]:
    codes = event_region_codes(event)
    found: list[ExposureFact] = []
    for target_id, entity_id in sorted(profile_ids.items()):
        latest: dict[str, tuple[date, float, list[str]]] = {}
        for fact in profiles.facts(entity_id, at=close_of(event.as_of)):
            usable = fact.kind == SlotKind.PROFILE_GEO and fact.value is not None
            if not usable or fact.key.startswith(QUARTERLY_SCOPE) or fact.key not in codes:
                continue
            current = latest.get(fact.key)
            if fact.value is not None and (current is None or fact.valid_from > current[0]):
                latest[fact.key] = (fact.valid_from, fact.value, sorted(fact.evidence_ids))
        found.extend(
            ExposureFact(
                target_id=target_id,
                kind=FactKind.REGIONAL_REVENUE,
                region=code,
                share=share_category(value),
                evidence_ids=ids,
            )
            for code, (_, value, ids) in sorted(latest.items())
        )
    return found


@dataclass
class Collected:
    evidence: dict[str, WorldEvidence] = field(default_factory=dict)
    claims: dict[Channel, list[tuple[ChannelClaimOut, str]]] = field(default_factory=dict)
    facts: dict[tuple[str, FactKind], set[str]] = field(default_factory=dict)
    noted: dict[str, tuple[str, set[str]]] = field(default_factory=dict)
    now: set[str] = field(default_factory=set)
    refusals: list[Refusal] = field(default_factory=list)


async def _checked(
    verifier: WorldVerifier,
    sink: Collected,
    role: WorldRole,
    item: tuple[str, str],
    subject: FactSubject | None = None,
    oldest: date | None = None,
) -> str | None:
    url, quote = item
    tiers = WORLD_ROLES[role].tiers
    checked = await verifier.check(url, quote, tiers, subject=subject, oldest=oldest)
    if checked.evidence is None:
        sink.refusals.append(Refusal(role=role, url=url[:200], reason=checked.reason or "refused"))
        return None
    sink.evidence.setdefault(checked.evidence.evidence_id, checked.evidence)
    return checked.evidence.evidence_id


def _label_ok(label: str) -> bool:
    text = label.strip()
    return len(text) <= MAX_LABEL_CHARS and rationale_ok(text)


async def _collect_scout(
    verifier: WorldVerifier, sink: Collected, output: ScoutOutput, as_of: date
) -> None:
    oldest = as_of - timedelta(days=SCOUT_LOOKBACK_DAYS)
    role = WorldRole.EVENT_SCOUT
    for item in output.items[:MAX_NOW_ITEMS]:
        found = await _checked(verifier, sink, role, (item.url, item.quote), oldest=oldest)
        if found is not None:
            sink.now.add(found)


async def _collect_researcher(
    verifier: WorldVerifier,
    sink: Collected,
    role: WorldRole,
    output: ResearcherOutput,
    targets: Mapping[str, CatalogueRow],
) -> None:
    channels = WORLD_ROLES[role].channels
    for claim in [c for c in output.claims if c.channel in channels][:MAX_CLAIMS]:
        found = await _checked(verifier, sink, role, (claim.url, claim.quote))
        if found is not None:
            sink.claims.setdefault(claim.channel, []).append((claim, found))
    kinds = FACT_KINDS.get(role, frozenset())
    facts = [f for f in output.facts if FactKind(f.kind) in kinds and f.target_id in targets]
    for fact in facts[:MAX_FACTS]:
        kind, row = FactKind(fact.kind), targets[fact.target_id]
        near = kind in NEAR_KINDS
        subject = FactSubject(row.target_id, row.name, row.symbol, near)
        found = await _checked(verifier, sink, role, (fact.url, fact.quote), subject)
        if found is not None:
            sink.facts.setdefault((fact.target_id, kind), set()).add(found)
    for note in [n for n in output.noted if _label_ok(n.label)][:MAX_NOTED]:
        found = await _checked(verifier, sink, role, (note.url, note.quote))
        if found is not None:
            label = note.label.strip()
            _, ids = sink.noted.setdefault(label.casefold(), (label, set()))
            ids.add(found)


def _research(
    event: WorldEvent, sink: Collected, regional: list[ExposureFact], searches: int
) -> WorldResearch:
    findings = [
        channel_finding(c, sink.claims.get(c, [])) for c in sorted(Channel, key=lambda c: c.value)
    ]
    facts = [
        ExposureFact(target_id=t, kind=k, evidence_ids=sorted(ids))
        for (t, k), ids in sorted(sink.facts.items())
    ]
    noted = [
        NotedChannel(text=label, evidence_ids=sorted(ids))
        for _, (label, ids) in sorted(sink.noted.items())
    ]
    return WorldResearch(
        event_id=event.event_id,
        as_of=event.as_of,
        evidence=[sink.evidence[k] for k in sorted(sink.evidence)],
        channels=findings,
        facts=sorted(
            [*facts, *regional], key=lambda f: (f.target_id, f.kind.value, f.region or "")
        ),
        noted=noted,
        now_evidence_ids=sorted(sink.now),
        refusals=sink.refusals,
        searches=searches,
    )


async def research_world(
    context: RunContext, event: WorldEvent, sources: WorldSources
) -> WorldResearch:
    cut = AsOfCut(event.as_of, event.as_of < context.run_day())
    search = sources.search if sources.search is not None and sources.search.available else None
    done: dict[WorldRole, RoleResult] = {}

    def job(role: WorldRole) -> Job:
        async def run() -> None:
            done[role] = await run_role(context, event, sources, search, cut, role)

        return run

    await run_together([job(r) for r in ROLE_ORDER])
    results = [done[r] for r in ROLE_ORDER]
    verifier = WorldVerifier(sources.pages, cut)
    sink = Collected()
    targets = {t.target_id: t for t in sources.targets}
    for result in results:
        if isinstance(result.output, ScoutOutput):
            await _collect_scout(verifier, sink, result.output, event.as_of)
        elif isinstance(result.output, ResearcherOutput):
            await _collect_researcher(verifier, sink, result.role, result.output, targets)
    regional = (
        []
        if sources.profiles is None
        else regional_facts(sources.profiles, sources.profile_ids, event)
    )
    return _research(event, sink, regional, sum(r.searches for r in results))
