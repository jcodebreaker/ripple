import asyncio
import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel

from ripple_contracts.enums import ResearchMode, SourceTier
from ripple_contracts.errors import BudgetExceeded
from ripple_contracts.models import RunRequest
from ripple_contracts.search import (
    ExtractedPage,
    SearchHit,
    SearchRequest,
    SearchResponse,
    SearchUsage,
)
from ripple_contracts.settings import Settings
from ripple_contracts.world import (
    Channel,
    ChannelDirection,
    ChannelJudgement,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    channel_modifier,
    is_neutral,
)
from ripple_engine import create_engine
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.budget import RunBudget
from ripple_research.roles import SONNET
from ripple_research.state.context import RunContext
from ripple_research.state.event_log import EventLog
from ripple_research.verify.as_of import AsOfCut
from ripple_research.world.channels import (
    WORLD_ROLES,
    FactSubject,
    WorldRole,
    WorldSources,
    WorldVerifier,
    agent_role,
    guard_judgement,
    research_budget_usd,
    research_world,
)
from ripple_research.world.sources import (
    ExtractReader,
    WorldSearchService,
    figures_allowed,
    world_screen,
    world_tier,
)
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.fake_search import FakeSearchProvider
from ripple_testing.research import FakeClock, make_viewer, research_kb_data
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue
from ripple_testing.world_fixture import us_iran_event

OFFICIAL = "https://www.eia.gov/analysis/strait-transit.htm"
LATE = "https://www.iea.org/reports/gas-outlook.htm"
WIRE = "https://www.reuters.com/world/fighting-update"
FILING = "https://www.sec.gov/Archives/edgar/data/1/2/northwind-10k.htm"
LISTING = "https://ofac.treasury.gov/recent-actions/designations"
OIL_QUOTE = "About 17 million barrels a day of crude pass through the strait"
SHIPPING_QUOTE = "Insurers raised war-risk premiums for tankers in the strait"
NOTE_QUOTE = "Port authorities ordered extra inspections of all inbound vessels"
GAS_QUOTE = "Liquefied gas cargoes from the region may face long delays"
WIRE_QUOTE = "Officials said strikes on military sites continued overnight"
FUEL_QUOTE = "Jet fuel is our largest operating expense after labour costs"
OLD_WIRE = "https://apnews.com/article/earlier-talks"
OLD_QUOTE = "Negotiators met for a second round of talks in the capital"
LISTING_QUOTE = "The following entities were added to the list of designated parties today"
PAGES = {
    OFFICIAL: (f"Strait report. {OIL_QUOTE}, analysts said. {NOTE_QUOTE}.", date(2026, 11, 20)),
    LATE: (f"Gas outlook. {GAS_QUOTE} into next year.", date(2026, 12, 5)),
    WIRE: (f"Update. {WIRE_QUOTE}, a ministry spokesperson said.", date(2026, 12, 3)),
    FILING: (f"Northwind Air annual report. {FUEL_QUOTE} and rose last year.", date(2026, 2, 20)),
    OLD_WIRE: (f"Talks. {OLD_QUOTE}.", date(2026, 10, 1)),
    LISTING: (f"Designations. {LISTING_QUOTE}: Harbor Petroleum.", date(2026, 11, 30)),
}
type Answer = dict[str, object]


def claim(channel: str, url: str, quote: str) -> Answer:
    return {
        "channel": channel,
        "applies": "yes",
        "direction": "up",
        "why": "supply_disruption",
        "url": url,
        "quote": quote,
    }


def fact(target_id: str, kind: str, url: str, quote: str) -> Answer:
    return {"target_id": target_id, "kind": kind, "url": url, "quote": quote}


def researcher(
    claims: Sequence[Answer] = (), facts: Sequence[Answer] = (), noted: Sequence[Answer] = ()
) -> Answer:
    return {"claims": list(claims), "facts": list(facts), "noted": list(noted)}


def key(role: WorldRole) -> str:
    return f"{agent_role(role)}:1:{role.value}"


class ScriptedBackend:
    def __init__(
        self,
        answers: dict[str, Answer],
        searches: dict[str, int] | None = None,
        charges: dict[str, float] | None = None,
    ) -> None:
        self.answers = answers
        self.searches = searches or {}
        self.charges = charges or {}
        self.requests: list[CallRequest[BaseModel]] = []
        self.tool_texts: dict[str, list[str]] = {}
        self.cancelled: list[str] = []
        self.hanging: list[str] = []

    async def _spend(self, request: CallRequest[BaseModel], amount: float) -> None:
        budget = request.run_budget
        assert budget is not None
        while len(self.hanging) < len(self.charges) - 1:
            await asyncio.sleep(0)
        await budget.reserve(amount)
        await budget.settle(amount, amount)

    async def _hang(self, key: str) -> None:
        self.hanging.append(key)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.append(key)
            raise

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        self.requests.append(request)
        charge = self.charges.get(request.key)
        if charge is not None and charge > 0:
            await self._spend(request, charge)
        elif charge is not None:
            await self._hang(request.key)
        texts = self.tool_texts.setdefault(request.key, [])
        for _ in range(self.searches.get(request.key, 0)):
            assert request.tools is not None
            outcome = await request.tools.execute("web_search", {"queries": ["strait"]})
            texts.append(outcome.text)
        empty: Answer = {"items": []} if request.key.endswith("event_scout") else researcher()
        answer = self.answers.get(request.key, empty)
        return CallResult(output=request.output_type.model_validate(answer), model=SONNET)

    async def aclose(self) -> None:
        return None


def provider(hits: Sequence[SearchHit] = ()) -> FakeSearchProvider:
    pages = [
        ExtractedPage(url=url, title="page", published_at=published, text=text)
        for url, (text, published) in PAGES.items()
    ]
    return FakeSearchProvider("parallel", hits=list(hits), pages=pages, extract_price_usd=0.001)


def context_for(
    tmp_path: Path, backend: ScriptedBackend, search: WorldSearchService, budget: RunBudget
) -> RunContext:
    clock = FakeClock()
    return RunContext(
        request=RunRequest(run_id="run_0000000000wd", question="world"),
        settings=Settings(),
        kb=InMemoryKB(research_kb_data()),
        engine=create_engine(),
        viewer=make_viewer(),
        filings=FakeFilingSource(tmp_path),
        clock=clock,
        log=EventLog("run_0000000000wd", clock),
        mode=ResearchMode.LIVE,
        backend=backend,
        budget=budget,
        search=search,
        opened_on=FAKE_AS_OF,
    )


def service(
    hits: Sequence[SearchHit] = (), cap_usd: float = 5.0
) -> tuple[WorldSearchService, FakeSearchProvider, RunBudget]:
    fake, budget = provider(hits), RunBudget(cap_usd)
    return WorldSearchService([fake], budget), fake, budget


@pytest.mark.parametrize(
    ("url", "tier"),
    [
        ("https://www.eia.gov/analysis/strait.htm", SourceTier.OFFICIAL),
        ("https://www.bis.doc.gov/index.php?option=page", SourceTier.OFFICIAL),
        ("https://www.eia.gov/todayinenergy/detail.php?id=61004", SourceTier.OFFICIAL),
        ("https://www.sec.gov/cgi-bin/browse-edgar?action=x&q=oil+will+rise", None),
        ("https://www.sec.gov/Archives/edgar/data/1/2/x.htm?q=oil+will+rise", None),
        ("https://home.treasury.gov/redirect?to=https://example.org/oil-will-rise", None),
        ("https://www.federalreserve.gov/page.htm?url=https%3A%2F%2Fexample.org", None),
        ("https://www.eia.gov/detail.php?id=next", None),
        ("https://www.eia.gov/detail.php?id=a%2Fb", None),
        ("https://home.treasury.gov/news/press-releases/sanctions", SourceTier.OFFICIAL),
        ("https://www.sec.gov/Archives/edgar/data/1/2/x.htm", SourceTier.FILING),
        ("https://www.reuters.com/world/middle-east/strikes", SourceTier.NEWS),
        ("https://apnews.com/article/strait-shipping", SourceTier.NEWS),
        ("http://www.eia.gov/analysis/strait.htm", None),
        ("https://eia.gov.example.com/analysis", None),
        ("https://fakeeia.gov/analysis", None),
        ("https://www.eia.gov/community/forum/strait", None),
        ("https://www.reuters.com/world/strikes?page=two", None),
        ("https://investor.nvidia.com/news/release.htm", None),
        ("https://www.doc.gov/news/release", None),
        ("https://www.example.org/strait", None),
    ],
)
def test_world_sources_map_to_tiers_and_refuse_echoing_or_redirecting_urls(
    url: str, tier: SourceTier | None
) -> None:
    assert world_tier(url) == tier


def test_only_official_sources_and_filings_may_carry_figures() -> None:
    assert [t for t in SourceTier if figures_allowed(t)] == [SourceTier.FILING, SourceTier.OFFICIAL]


class DictReader:
    def __init__(self, text: str, published: date | None, served: str | None = None) -> None:
        self.text = text
        self.published = published
        self.served = served
        self.reads: list[str] = []

    async def read(self, url: str) -> ExtractedPage | None:
        self.reads.append(url)
        page_url = self.served or url
        return ExtractedPage(url=page_url, published_at=self.published, text=self.text)


ALL_TIERS = frozenset(SourceTier)


async def reason(reader: DictReader, url: str, quote: str, strict: bool = False) -> str | None:
    verifier = WorldVerifier(reader, AsOfCut(FAKE_AS_OF, strict))
    checked = await verifier.check(url, quote, ALL_TIERS)
    assert (checked.evidence is None) == (checked.reason is not None)
    return checked.reason


async def test_the_verifier_refuses_echoed_long_moved_or_badly_dated_quotes() -> None:
    echo = "Oil will rise sharply when the strait closes to tankers"
    echo_url = "https://www.eia.gov/todayinenergy/detail.php?id=oil-will-rise-sharply"
    assert world_tier(echo_url) is SourceTier.OFFICIAL
    page = DictReader(f"Search results. {echo}. Nothing else.", date(2026, 12, 1))
    assert "own URL" in (await reason(page, echo_url, echo) or "")
    slug = "https://www.eia.gov/analysis/oil-will-rise-sharply-when-the-strait-closes-to-tankers"
    assert "own URL" in (await reason(page, slug, echo) or "")
    long_quote = " ".join(["tankers"] * 26)
    assert "twenty-five words" in (
        await reason(DictReader(long_quote, None), OFFICIAL, long_quote) or ""
    )
    moved = DictReader(f"Report. {OIL_QUOTE}.", date(2026, 12, 1), "https://www.example.org/x")
    assert "requested source" in (await reason(moved, OFFICIAL, OIL_QUOTE) or "")
    assert (
        await reason(DictReader(f"Report. {OIL_QUOTE}.", FAKE_AS_OF), OFFICIAL, OIL_QUOTE) is None
    )
    undated = DictReader(f"Report. {OIL_QUOTE}.", None)
    assert await reason(undated, OFFICIAL, OIL_QUOTE) is None
    assert "no date" in (await reason(undated, OFFICIAL, OIL_QUOTE, strict=True) or "")


def test_an_undated_hit_is_dropped_when_the_question_is_as_of_an_earlier_day() -> None:
    hits = [SearchHit(url=OFFICIAL), SearchHit(url=WIRE, published_at=FAKE_AS_OF)]
    response = SearchResponse(hits=hits, usage=SearchUsage(provider="fake"))
    for strict, kept in ((True, [WIRE]), (False, [OFFICIAL, WIRE])):
        request = SearchRequest(
            objective="o", queries=["q"], published_before=FAKE_AS_OF, strict_dates=strict
        )
        screened = world_screen(response, request)
        assert [h.url for h in screened.hits] == kept


async def test_a_fact_must_name_its_own_company_on_the_page() -> None:
    filing = DictReader(PAGES[FILING][0], PAGES[FILING][1])
    listing = DictReader(PAGES[LISTING][0], PAGES[LISTING][1])
    northwind = FactSubject("stk_northwind_air", "Northwind Air", "ZZNA", near=False)
    harbor = FactSubject("stk_harbor_petroleum", "Harbor Petroleum", "ZZHP", near=True)
    cut = AsOfCut(FAKE_AS_OF, False)
    own = await WorldVerifier(filing, cut).check(FILING, FUEL_QUOTE, ALL_TIERS, subject=northwind)
    other = await WorldVerifier(filing, cut).check(FILING, FUEL_QUOTE, ALL_TIERS, subject=harbor)
    listed = await WorldVerifier(listing, cut).check(
        LISTING, LISTING_QUOTE, ALL_TIERS, subject=harbor
    )
    unlisted = await WorldVerifier(listing, cut).check(
        LISTING, LISTING_QUOTE, ALL_TIERS, subject=northwind
    )
    assert own.evidence is not None
    assert listed.evidence is not None
    assert "filer" in (other.reason or "")
    assert "near the quote" in (unlisted.reason or "")


async def test_research_keeps_only_verified_quotes_and_leaves_uncited_channels_neutral(
    tmp_path: Path,
) -> None:
    answers: dict[str, Answer] = {
        key(WorldRole.EVENT_SCOUT): {
            "items": [
                {"url": WIRE, "quote": WIRE_QUOTE},
                {"url": OLD_WIRE, "quote": OLD_QUOTE},
            ]
        },
        key(WorldRole.ENERGY_SHIPPING): researcher(
            claims=[
                claim("oil", OFFICIAL, OIL_QUOTE),
                claim("shipping", OFFICIAL, SHIPPING_QUOTE),
                claim("natural_gas", LATE, GAS_QUOTE),
                claim("defence", OFFICIAL, OIL_QUOTE),
            ],
            noted=[{"label": "Port inspections", "url": OFFICIAL, "quote": NOTE_QUOTE}],
        ),
        key(WorldRole.RATES_FX_RISK): researcher(claims=[claim("defence", WIRE, WIRE_QUOTE)]),
        key(WorldRole.TRADE_CONTROLS): researcher(
            facts=[fact("stk_northwind_air", "sanctions_listed", LISTING, LISTING_QUOTE)]
        ),
        key(WorldRole.REGIONAL_INPUTS): researcher(
            facts=[
                fact("stk_northwind_air", "input_cost", FILING, FUEL_QUOTE),
                fact("stk_harbor_petroleum", "input_cost", FILING, FUEL_QUOTE),
            ]
        ),
    }
    search, _, budget = service()
    context = context_for(tmp_path, ScriptedBackend(answers), search, budget)
    sources = WorldSources(
        pages=ExtractReader(search), search=search, targets=fake_catalogue().rows
    )
    research = await research_world(context, us_iran_event(), sources)

    oil = research.finding(Channel.OIL)
    assert (oil.applies, oil.direction, oil.cited) == ("yes", "up", True)
    by_id = {e.evidence_id: e for e in research.evidence}
    for channel in (Channel.SHIPPING, Channel.NATURAL_GAS, Channel.DEFENCE, Channel.CHIPS):
        finding = research.finding(channel)
        assert (finding.applies, finding.direction, finding.evidence_ids) == (
            "unclear",
            "unclear",
            [],
        )
    reasons = {(r.role, r.url): r.reason for r in research.refusals}
    assert "after the as-of" in reasons[(WorldRole.ENERGY_SHIPPING, LATE)]
    assert "source list" in reasons[(WorldRole.RATES_FX_RISK, WIRE)]
    assert "near the quote" in reasons[(WorldRole.TRADE_CONTROLS, LISTING)]
    assert "look-back" in reasons[(WorldRole.EVENT_SCOUT, OLD_WIRE)]
    assert [n.text for n in research.noted] == ["Port inspections"]
    assert [(f.target_id, f.kind.value) for f in research.facts] == [
        ("stk_northwind_air", "input_cost")
    ]
    assert len(research.now_evidence_ids) == 1
    assert by_id[research.now_evidence_ids[0]].tier is SourceTier.NEWS

    loud = ChannelJudgement(
        version_id="yours",
        channel=Channel.SHIPPING,
        reach=ChannelReach.YES,
        direction=ChannelDirection.OPPOSITE,
        strength=ChannelStrength.MUCH_STRONGER,
        timing=ChannelTiming.SAME_SESSION,
        confidence=Confidence.HIGH,
        rationale="Shipping lanes close.",
        evidence_ids=sorted(oil.evidence_ids),
    )
    guarded = guard_judgement(
        loud, research.finding(Channel.SHIPPING).evidence_ids, ChannelReach.YES
    )
    assert is_neutral(channel_modifier(guarded))
    kept = guard_judgement(
        loud.model_copy(update={"channel": Channel.OIL}), oil.evidence_ids, ChannelReach.YES
    )
    assert kept.evidence_ids == oil.evidence_ids
    assert not is_neutral(channel_modifier(kept))
    switched_off = guard_judgement(loud, [], ChannelReach.NO)
    assert switched_off.reach is ChannelReach.NO
    assert switched_off.direction is ChannelDirection.SAME_AS_HISTORY
    assert not channel_modifier(switched_off).active


async def test_each_agent_keeps_to_its_search_and_cost_budget_and_the_cut_screens_hits(
    tmp_path: Path,
) -> None:
    hits = [
        SearchHit(url=OFFICIAL, published_at=date(2026, 11, 20)),
        SearchHit(url=LATE, published_at=date(2026, 12, 5)),
        SearchHit(url="https://www.example.org/strait", published_at=date(2026, 11, 20)),
    ]
    search, fake, budget = service(hits)
    scout = key(WorldRole.EVENT_SCOUT)
    backend = ScriptedBackend({}, {scout: 5})
    context = context_for(tmp_path, backend, search, budget)
    sources = WorldSources(pages=ExtractReader(search), search=search)
    await research_world(context, us_iran_event(), sources)

    assert len(fake.requests) == 3
    texts = backend.tool_texts[scout]
    assert "limit for this agent is reached" in texts[3]
    assert "limit for this agent is reached" in texts[4]
    first = json.loads(texts[0])
    assert [r["url"] for r in first["results"]] == [OFFICIAL]
    assert first["dropped"] == 2
    assert {r.key for r in backend.requests} == {key(r) for r in WorldRole}
    for request in backend.requests:
        assert request.model == SONNET
        assert request.limits.cost_budget_usd == pytest.approx(0.40)
        assert request.limits.max_tool_calls <= 4
    assert all(c.max_searches == 3 for c in WORLD_ROLES.values())
    assert research_budget_usd() == pytest.approx(0.40 + 1.60)

    reader = DictReader(f"Report. {OIL_QUOTE}.", date(2026, 12, 1))
    verifier = WorldVerifier(reader, AsOfCut(FAKE_AS_OF, False), max_pages=2)
    for index in range(3):
        await verifier.check(f"{OFFICIAL}-{index}", OIL_QUOTE, {SourceTier.OFFICIAL})
    capped = await verifier.check(f"{OFFICIAL}-x", OIL_QUOTE, {SourceTier.OFFICIAL})
    assert len(reader.reads) == 2
    assert capped.reason is not None
    assert "page-read limit" in capped.reason


async def test_research_stops_at_the_run_cost_cap_and_cancels_the_other_agents(
    tmp_path: Path,
) -> None:
    search, _, budget = service(cap_usd=0.40)
    hanging = {key(r): 0.0 for r in WorldRole if r is not WorldRole.EVENT_SCOUT}
    backend = ScriptedBackend({}, charges={key(WorldRole.EVENT_SCOUT): 0.40, **hanging})
    context = context_for(tmp_path, backend, search, budget)
    sources = WorldSources(pages=ExtractReader(search), search=search)
    with pytest.raises(BudgetExceeded):
        await research_world(context, us_iran_event(), sources)
    assert sorted(backend.cancelled) == sorted(hanging)
    assert budget.spent_usd == pytest.approx(0.40)
