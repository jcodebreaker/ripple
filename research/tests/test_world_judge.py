import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel

from ripple_contracts.enums import AgentRole, AgentState, JudgementFlag, SourceTier
from ripple_contracts.settings import Settings
from ripple_contracts.world import (
    Channel,
    ChannelDirection,
    ChannelReach,
    ChannelStrength,
    ChannelTiming,
    Confidence,
    EventLibrary,
    EventType,
    NewsCall,
    NotedChannel,
    WorldSpec,
    channel_modifier,
    is_neutral,
    neutral_judgement,
)
from ripple_engine import SHIPPED_WORLD_REGISTRY
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.budget import RunBudget, micro_usd
from ripple_research.backends.fixtures import load_recording
from ripple_research.backends.replay import ReplayBackend
from ripple_research.backends.request import output_schema
from ripple_research.roles import OPUS
from ripple_research.world import judge as judge_module
from ripple_research.world.channels import (
    CHANNEL_ROLE,
    ChannelFinding,
    ExposureFact,
    FactKind,
    ShareCategory,
    Why,
    WorldEvidence,
    WorldResearch,
    evidence_id,
    load_world_prompt,
)
from ripple_research.world.judge import (
    CHANNEL_JUDGE_RUN_USD,
    MAX_ANALOGUES,
    MAX_EXPOSURES,
    SKIPPED_DETAIL,
    ChannelJudgeConfig,
    ChannelJudgeOutcome,
    ChannelJudgeOutput,
    ChannelReading,
    JudgedChannel,
    channel_judge_manifest,
    channel_judge_status,
    channel_judgement_key,
    check_channel,
    judge_channels,
    judge_request,
    request_ceiling_usd,
    schema_sha256,
    shown_pack,
    world_budgets,
)
from ripple_research.world.pack import ChannelJudgeInput, ChannelJudgePack, build_channel_pack
from ripple_testing.research import FakeClock
from ripple_testing.world_fakes import fake_catalogue, fake_library
from ripple_testing.world_fixture import make_world_spec, us_iran_event

type Json = dict[str, object]
RECORDING = Path(__file__).parent / "world_judge_recording.json"
LIBRARY = Path(__file__).parents[2] / "data" / "seed" / "world" / "events.json"
OIL = (
    "https://www.eia.gov/todayinenergy/strait-transit.htm",
    "Tanker traffic through the strait slowed as shippers waited for guidance",
)
SHIPPING = (
    "https://www.eia.gov/analysis/strait-shipping.htm",
    "War-risk insurance premiums for tankers calling at Gulf ports rose sharply this month",
)
GOLD = (
    "https://www.federalreserve.gov/newsevents/speech/haven-flows.htm",
    "Investors moved toward safe assets as tensions in the region rose",
)
WIRE = (
    "https://www.reuters.com/world/middle-east/strikes-update",
    "Officials said strikes on military sites continued overnight",
)
E_OIL, E_SHIPPING, E_GOLD, E_WIRE = (evidence_id(u, q) for u, q in (OIL, SHIPPING, GOLD, WIRE))
CITED = {
    Channel.OIL: (E_OIL, Why.SUPPLY_DISRUPTION),
    Channel.SHIPPING: (E_SHIPPING, Why.REROUTING),
    Channel.GOLD_HAVEN: (E_GOLD, Why.SAFE_HAVEN),
}
DEFAULT = SHIPPED_WORLD_REGISTRY.default_reach(EventType.ARMED_CONFLICT)
VERSIONS = ("de_escalation", "escalation", "yours")
GOOD = "Shipping through the strait would tend to slow, as the cited report says."


def source(url: str, quote: str, tier: SourceTier, published: date) -> WorldEvidence:
    return WorldEvidence(
        evidence_id=evidence_id(url, quote),
        url=url,
        tier=tier,
        published_at=published,
        quote=quote,
        passage=f"{quote}.",
    )


def fixture_input() -> ChannelJudgeInput:
    event = us_iran_event()
    evidence = [
        source(*OIL, SourceTier.OFFICIAL, date(2026, 11, 28)),
        source(*SHIPPING, SourceTier.OFFICIAL, date(2026, 11, 20)),
        source(*GOLD, SourceTier.OFFICIAL, date(2026, 11, 25)),
        source(*WIRE, SourceTier.NEWS, date(2026, 12, 3)),
    ]
    findings = []
    for channel in sorted(Channel, key=lambda c: c.value):
        role = CHANNEL_ROLE[channel]
        if channel in CITED:
            found, why = CITED[channel]
            findings.append(
                ChannelFinding(
                    channel=channel,
                    role=role,
                    applies="yes",
                    direction="up",
                    whys=[why],
                    evidence_ids=[found],
                )
            )
        else:
            findings.append(
                ChannelFinding(channel=channel, role=role, applies="unclear", direction="unclear")
            )
    research = WorldResearch(
        event_id=event.event_id,
        as_of=event.as_of,
        evidence=sorted(evidence, key=lambda e: e.evidence_id),
        channels=findings,
        facts=[],
        noted=[],
        now_evidence_ids=[E_WIRE],
        refusals=[],
        searches=4,
    )
    return build_channel_pack(event, research, fake_library().events, fake_catalogue().rows)


def reading(channel: Channel, **update: object) -> Json:
    base: Json = {
        "channel": channel.value,
        "reach": DEFAULT[channel].value,
        "direction": "same_as_history",
        "strength": "typical",
        "timing": None,
        "confidence": "low",
        "rationale": "No source in the pack bears on this channel for this version.",
        "evidence_ids": [],
    }
    return {**base, **update}


def answer(
    changes: Mapping[tuple[str, Channel], Json] | None = None,
    news: Mapping[str, Json] | None = None,
    drop: Sequence[tuple[str, Channel]] = (),
) -> Json:
    changes, news = changes or {}, news or {}
    quiet: Json = {"call": "no_signal", "confidence": "low", "evidence_ids": []}
    return {
        "versions": [
            {
                "version_id": v,
                "channels": [
                    reading(c, **changes.get((v, c), {}))
                    for c in sorted(Channel, key=lambda c: c.value)
                    if (v, c) not in drop
                ],
                "news": news.get(v, quiet),
            }
            for v in VERSIONS
        ]
    }


class Scripted:
    def __init__(self, payload: Callable[[str], Json], cost: float = 0.0, hold: int = 0) -> None:
        self.payload = payload
        self.cost = cost
        self.hold = hold
        self.held = 0
        self.requests: list[CallRequest[BaseModel]] = []

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        self.requests.append(request)
        budget = request.run_budget
        if budget is not None:
            ceiling = request_ceiling_usd(request)
            await budget.reserve(ceiling)
            self.held += 1
            async with asyncio.timeout(1.0):
                while self.held < self.hold:
                    await asyncio.sleep(0)
            budget.release(ceiling, self.cost)
        output = request.output_type.model_validate(self.payload(request.key))
        return CallResult(output=output, model=OPUS, served_model=OPUS, cost_usd=self.cost)

    async def aclose(self) -> None:
        return None


def by_slot(outcome: ChannelJudgeOutcome) -> dict[tuple[str, Channel], JudgedChannel]:
    return {
        (c.judgement.version_id, c.judgement.channel): c for c in outcome.judgement_set.channels
    }


def neutral_at_default(judged: JudgedChannel) -> bool:
    j = judged.judgement
    return j == neutral_judgement(j.version_id, j.channel, DEFAULT[j.channel])


def numeric_types(node: object) -> list[str]:
    if isinstance(node, dict):
        found = [str(node["type"])] if node.get("type") in ("number", "integer") else []
        return found + [t for v in node.values() for t in numeric_types(v)]
    if isinstance(node, list):
        return [t for v in node for t in numeric_types(v)]
    return []


async def test_a_recorded_run_over_the_offline_fixture_feeds_every_version_spec() -> None:
    source_input = fixture_input()
    backend = ReplayBackend(load_recording(RECORDING), 0.0, FakeClock())
    outcome = await judge_channels(source_input, backend, RunBudget(CHANNEL_JUDGE_RUN_USD))
    judged = outcome.judgement_set
    assert (outcome.calls, outcome.failures, judged.flags) == (3, {}, [])
    assert judged.served_models == [OPUS]
    assert judged.pack_hash == source_input.pack_hash
    assert judged.shown_pack_hash == source_input.pack_hash
    assert outcome.model_ids == {
        "channel_judge": OPUS,
        "channel_researcher": "claude-sonnet-5-5",
        "event_scout": "claude-sonnet-5-5",
    }
    slots = by_slot(outcome)
    assert len(slots) == len(VERSIONS) * len(Channel)

    escalation = slots[("escalation", Channel.OIL)].judgement
    assert (escalation.reach, escalation.direction, escalation.strength) == (
        ChannelReach.YES,
        ChannelDirection.SAME_AS_HISTORY,
        ChannelStrength.STRONGER,
    )
    assert (escalation.timing, escalation.confidence) == (
        ChannelTiming.SAME_SESSION,
        Confidence.HIGH,
    )
    assert escalation.evidence_ids == [E_OIL]
    calm = slots[("de_escalation", Channel.OIL)].judgement
    assert (calm.reach, calm.strength) == (ChannelReach.POSSIBLE, ChannelStrength.WEAKER)
    gold = slots[("yours", Channel.GOLD_HAVEN)]
    assert gold.flags == [JudgementFlag.SAMPLES_DISAGREE]
    assert gold.judgement.direction is ChannelDirection.SAME_AS_HISTORY
    assert gold.judgement.confidence is Confidence.LOW
    chips = slots[("yours", Channel.CHIPS)]
    assert neutral_at_default(chips)
    assert not channel_modifier(chips.judgement).active
    uncited = [c for c in Channel if c not in CITED]
    assert all(neutral_at_default(slots[(v, c)]) for v in VERSIONS for c in uncited)

    news = judged.news
    assert news.version_id == "yours"
    calls = {c.version_id: (c.call, c.confidence, c.evidence_ids) for c in news.per_version}
    assert calls == {
        "de_escalation": (NewsCall.NO_SIGNAL, Confidence.LOW, []),
        "escalation": (NewsCall.CONSISTENT, Confidence.LOW, [E_WIRE]),
        "yours": (NewsCall.POINTS_TO, Confidence.MEDIUM, [E_WIRE]),
    }
    assert not any(ch.isdigit() for c in judged.channels for ch in c.judgement.rationale)

    event, catalogue, library = us_iran_event(), fake_catalogue(), fake_library()
    for version_id in VERSIONS:
        spec = make_world_spec(event, version_id, catalogue, library)
        dumped = {**spec.model_dump(), "judgements": judged.judgements(version_id)}
        rebuilt = WorldSpec.model_validate(dumped)
        assert [j.version_id for j in rebuilt.judgements] == [version_id] * len(Channel)

    status = channel_judge_status(judged)
    assert (status.role, status.state, status.agent_id) == (
        AgentRole.CHANNEL_JUDGE,
        AgentState.DONE,
        "channel_judge",
    )


def max_input() -> ChannelJudgeInput:
    event = us_iran_event()
    words = "tanker insurers rerouted cargoes away from the strait while officials met "
    official = [
        source(
            f"https://www.eia.gov/analysis/report-{n}.htm",
            f"Report {n} on the strait",
            SourceTier.OFFICIAL,
            date(2026, 11, 20),
        )
        for n in range(42)
    ]
    wires = [
        source(
            f"https://www.reuters.com/world/update-{n}",
            f"Update {n} on the strait",
            SourceTier.NEWS,
            date(2026, 12, 2),
        )
        for n in range(6)
    ]
    evidence = [e.model_copy(update={"passage": (words * 20)[:1400]}) for e in [*official, *wires]]
    ids = [e.evidence_id for e in official]
    findings = []
    for index, channel in enumerate(sorted(Channel, key=lambda c: c.value)):
        findings.append(
            ChannelFinding(
                channel=channel,
                role=CHANNEL_ROLE[channel],
                applies="yes",
                direction="up",
                whys=[Why.SUPPLY_DISRUPTION],
                evidence_ids=sorted(ids[3 * index : 3 * index + 3]),
            )
        )
    shares = [ShareCategory.LARGE, ShareCategory.MEDIUM, ShareCategory.SMALL]
    regional = [
        ExposureFact(
            target_id=f"stk_name_{n:03d}",
            kind=FactKind.REGIONAL_REVENUE,
            region="asia_pacific",
            share=shares[n % 3],
        )
        for n in range(100)
    ]
    facts = [
        ExposureFact(target_id=f"stk_cost_{n:02d}", kind=FactKind.INPUT_COST, evidence_ids=[ids[n]])
        for n in range(10)
    ]
    noted = [NotedChannel(text=f"Mechanism {chr(97 + n)}", evidence_ids=[ids[n]]) for n in range(8)]
    research = WorldResearch(
        event_id=event.event_id,
        as_of=event.as_of,
        evidence=sorted(evidence, key=lambda e: e.evidence_id),
        channels=findings,
        facts=sorted(
            [*regional, *facts], key=lambda f: (f.target_id, f.kind.value, f.region or "")
        ),
        noted=noted,
        now_evidence_ids=sorted(e.evidence_id for e in wires),
        refusals=[],
        searches=12,
    )
    library = EventLibrary.model_validate_json(LIBRARY.read_text("utf-8"))
    return build_channel_pack(event, research, library.events, fake_catalogue().rows)


def ceiling(pack: ChannelJudgePack) -> float:
    return request_ceiling_usd(judge_request(pack, DEFAULT, ChannelJudgeConfig(), None, 0))


async def test_three_calls_on_a_maximal_pack_fit_the_judge_budget_by_their_real_ceiling() -> None:
    full = max_input()
    assert len(full.pack.analogues) == 47
    assert len(full.pack.passages) == 40
    assert 3 * ceiling(full.pack) > CHANNEL_JUDGE_RUN_USD

    shown = shown_pack(full.pack, DEFAULT, ChannelJudgeConfig(), CHANNEL_JUDGE_RUN_USD)
    assert shown is not None
    assert 3 * micro_usd(ceiling(shown)) <= micro_usd(CHANNEL_JUDGE_RUN_USD)
    assert len(shown.analogues) <= MAX_ANALOGUES
    assert len(shown.exposures) <= MAX_EXPOSURES
    assert all(c.cited for c in shown.channels)
    assert all(c.evidence_ids[0] in c.evidence_ids for c in shown.channels)
    firsts = {c.channel: c.evidence_ids[0] for c in full.pack.channels}
    assert all(firsts[c.channel] in c.evidence_ids for c in shown.channels)

    trimmed = shown_pack(full.pack, DEFAULT, ChannelJudgeConfig(), 1.12)
    assert trimmed is not None
    assert 3 * micro_usd(ceiling(trimmed)) <= micro_usd(1.12)
    assert (trimmed.noted, trimmed.exposures) == ([], [])
    assert len(trimmed.passages) == len(Channel)
    assert shown_pack(full.pack, DEFAULT, ChannelJudgeConfig(), 1.10) is None
    assert all(firsts[c.channel] in c.evidence_ids for c in trimmed.channels)

    backend = Scripted(lambda key: answer(), cost=0.30, hold=3)
    budget = RunBudget(CHANNEL_JUDGE_RUN_USD)
    outcome = await judge_channels(full, backend, budget)
    assert len(backend.requests) == 3
    assert outcome.judgement_set.flags == []
    assert outcome.judgement_set.shown_pack_hash != full.pack_hash
    assert budget.spent_usd == pytest.approx(0.90)

    tight = await judge_channels(full, Scripted(lambda key: answer()), RunBudget(0.50))
    assert (tight.calls, tight.judgement_set.flags) == (0, [JudgementFlag.JUDGE_BUDGET])


async def test_the_checks_run_in_order_and_fall_back_to_history_not_to_unclear() -> None:
    bogus = "wclm_ffffffffffffffff"
    changes: dict[tuple[str, Channel], Json] = {
        ("yours", Channel.OIL): {
            "strength": "stronger",
            "timing": "next_session",
            "confidence": "medium",
            "rationale": GOOD,
            "evidence_ids": [bogus, E_OIL],
        },
        ("escalation", Channel.OIL): {
            "direction": "opposite",
            "confidence": "medium",
            "rationale": "Oil would tend to fall here, unlike in past conflicts.",
            "evidence_ids": [E_OIL],
        },
        ("de_escalation", Channel.OIL): {
            "strength": "weaker",
            "confidence": "medium",
            "rationale": "Oil would tend to move about twenty percent less.",
            "evidence_ids": [E_OIL],
        },
        ("yours", Channel.SHIPPING): {
            "direction": "opposite",
            "confidence": "high",
            "rationale": GOOD,
        },
        ("yours", Channel.GOLD_HAVEN): {
            "direction": "opposite",
            "confidence": "low",
            "rationale": GOOD,
            "evidence_ids": [E_GOLD],
        },
        ("escalation", Channel.GOLD_HAVEN): {
            "direction": "unclear",
            "confidence": "medium",
            "rationale": "Rates of 5% are cited.",
            "evidence_ids": [E_GOLD],
        },
        ("yours", Channel.DEFENCE): {
            "strength": "much_stronger",
            "confidence": "high",
            "rationale": GOOD,
            "evidence_ids": [E_OIL],
        },
        ("yours", Channel.CHIPS): {
            "reach": "yes",
            "strength": "stronger",
            "confidence": "high",
            "rationale": GOOD,
            "evidence_ids": [E_OIL],
        },
    }
    news: dict[str, Json] = {
        "yours": {"call": "points_to", "confidence": "high", "evidence_ids": [E_OIL]},
    }
    backend = Scripted(lambda key: answer(changes, news))
    outcome = await judge_channels(fixture_input(), backend, RunBudget(CHANNEL_JUDGE_RUN_USD))
    slots = by_slot(outcome)

    oil = slots[("yours", Channel.OIL)]
    assert oil.flags == [JudgementFlag.BAD_CITATION]
    assert (oil.judgement.strength, oil.judgement.evidence_ids) == (
        ChannelStrength.STRONGER,
        [E_OIL],
    )
    assert oil.judgement.rationale == GOOD
    grounded = slots[("escalation", Channel.OIL)]
    assert grounded.flags == []
    assert grounded.judgement.direction is ChannelDirection.OPPOSITE
    assert channel_modifier(grounded.judgement).p_flip > 0.5
    worded = slots[("de_escalation", Channel.OIL)]
    assert worded.flags == [JudgementFlag.RATIONALE_REPLACED]
    assert "twenty" not in worded.judgement.rationale
    assert worded.judgement.strength is ChannelStrength.WEAKER

    for channel in (Channel.SHIPPING, Channel.GOLD_HAVEN):
        flipped = slots[("yours", channel)]
        assert flipped.flags == [JudgementFlag.FLIP_UNGROUNDED]
        assert neutral_at_default(flipped)
        assert is_neutral(channel_modifier(flipped.judgement))

    unclear = slots[("escalation", Channel.GOLD_HAVEN)]
    assert unclear.judgement.direction is ChannelDirection.UNCLEAR
    assert unclear.flags == [JudgementFlag.RATIONALE_REPLACED]
    assert not any(ch.isdigit() for ch in unclear.judgement.rationale)

    defence = slots[("yours", Channel.DEFENCE)]
    assert defence.flags == [JudgementFlag.UNGROUNDED]
    assert neutral_at_default(defence)
    assert is_neutral(channel_modifier(defence.judgement))

    chips = slots[("yours", Channel.CHIPS)]
    assert chips.flags == [JudgementFlag.UNGROUNDED]
    assert chips.judgement.reach is ChannelReach.NO
    assert not channel_modifier(chips.judgement).active

    yours = next(c for c in outcome.judgement_set.news.per_version if c.version_id == "yours")
    assert (yours.call, yours.evidence_ids) == (NewsCall.NO_SIGNAL, [])
    assert outcome.judgement_set.news.version_id is None


def test_a_wire_never_grounds_a_channel() -> None:
    source_input = fixture_input()
    with pytest.raises(ValueError, match="news passage"):
        ChannelJudgePack.model_validate(
            {
                **source_input.pack.model_dump(),
                "channels": [
                    c.model_copy(update={"evidence_ids": [E_WIRE]})
                    if c.channel is Channel.OIL
                    else c
                    for c in source_input.pack.channels
                ],
            }
        )
    tampered = source_input.pack.model_copy(
        update={
            "channels": [
                c.model_copy(update={"evidence_ids": [E_WIRE], "cited": True})
                if c.channel is Channel.DEFENCE
                else c
                for c in source_input.pack.channels
            ]
        }
    )
    loud = ChannelReading.model_validate(
        reading(
            Channel.DEFENCE,
            strength="stronger",
            confidence="high",
            rationale=GOOD,
            evidence_ids=[E_WIRE],
        )
    )
    defence = check_channel(tampered, "yours", Channel.DEFENCE, [loud] * 3, ChannelReach.YES)
    assert defence.flags == [JudgementFlag.UNGROUNDED]
    assert neutral_at_default(defence)


async def test_samples_aggregate_by_lower_median_and_majority_with_history_as_fallback() -> None:
    oil = [
        {
            "reach": "yes",
            "strength": "much_stronger",
            "confidence": "high",
            "evidence_ids": [E_OIL],
        },
        {"reach": "yes", "strength": "stronger", "confidence": "high", "evidence_ids": [E_OIL]},
        {"reach": "possible", "strength": "typical", "confidence": "medium", "evidence_ids": []},
    ]
    directions = ["same_as_history", "opposite", "unclear"]
    gold = [("opposite", [E_GOLD]), ("opposite", []), ("same_as_history", [E_GOLD])]
    calls = [("points_to", [E_WIRE]), ("points_to", []), ("consistent", [E_WIRE])]

    def payload(key: str) -> Json:
        k = int(key.rsplit(":", 1)[1])
        changes: dict[tuple[str, Channel], Json] = {
            ("yours", Channel.OIL): {**oil[k], "timing": "same_session", "rationale": GOOD},
            ("yours", Channel.SHIPPING): {
                "direction": directions[k],
                "confidence": "high",
                "rationale": GOOD,
                "evidence_ids": [E_SHIPPING],
            },
            ("escalation", Channel.GOLD_HAVEN): {
                "direction": gold[k][0],
                "confidence": "high",
                "rationale": GOOD,
                "evidence_ids": gold[k][1],
            },
        }
        news: dict[str, Json] = {
            "yours": {"call": calls[k][0], "confidence": "high", "evidence_ids": calls[k][1]},
        }
        drop = [("escalation", Channel.RATES)] if k > 0 else []
        return answer(changes, news, drop=drop)

    outcome = await judge_channels(
        fixture_input(), Scripted(payload), RunBudget(CHANNEL_JUDGE_RUN_USD)
    )
    slots = by_slot(outcome)
    oil_judged = slots[("yours", Channel.OIL)]
    j = oil_judged.judgement
    assert (j.reach, j.strength, j.direction) == (
        ChannelReach.YES,
        ChannelStrength.STRONGER,
        ChannelDirection.SAME_AS_HISTORY,
    )
    assert (j.confidence, j.evidence_ids, j.timing) == (
        Confidence.MEDIUM,
        [E_OIL],
        ChannelTiming.SAME_SESSION,
    )
    assert oil_judged.flags == [JudgementFlag.SAMPLES_DISAGREE]
    assert len(oil_judged.samples) == 3

    split = slots[("yours", Channel.SHIPPING)]
    assert split.judgement.direction is ChannelDirection.SAME_AS_HISTORY
    assert split.judgement.confidence is Confidence.MEDIUM
    assert split.flags == [JudgementFlag.SAMPLES_DISAGREE]

    minority = slots[("escalation", Channel.GOLD_HAVEN)]
    assert minority.flags == [JudgementFlag.FLIP_UNGROUNDED, JudgementFlag.SAMPLES_DISAGREE]
    assert neutral_at_default(minority)

    yours = next(c for c in outcome.judgement_set.news.per_version if c.version_id == "yours")
    assert yours.call is NewsCall.NO_SIGNAL

    missing = slots[("escalation", Channel.RATES)]
    assert missing.flags == [JudgementFlag.JUDGE_MISSING]
    assert neutral_at_default(missing)


async def test_one_call_of_three_samples_judges_every_version() -> None:
    source_input = fixture_input()
    backend = Scripted(lambda key: answer(), cost=0.30, hold=3)
    outcome = await judge_channels(source_input, backend, RunBudget(CHANNEL_JUDGE_RUN_USD))

    assert sorted(r.key for r in backend.requests) == [f"channel_judge:0:{k}" for k in range(3)]
    for request in backend.requests:
        assert (request.role, request.model, request.fallbacks) == (
            AgentRole.CHANNEL_JUDGE,
            OPUS,
            False,
        )
        assert request.tools is None
        assert all(f"{v}" in request.user.split("\n", 1)[0] for v in VERSIONS)
        assert request.user.count("```") == 2
        body = request.user.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
        assert json.loads(body) == source_input.pack.model_dump(mode="json")
    assert outcome.judgement_set.cost_usd == pytest.approx(0.90)
    assert channel_judge_status(outcome.judgement_set).cost_usd == pytest.approx(0.90)
    assert {c.judgement.version_id for c in outcome.judgement_set.channels} == set(VERSIONS)

    budgets = world_budgets(Settings())
    assert budgets.judge is not None
    assert budgets.judge.cap_usd == pytest.approx(CHANNEL_JUDGE_RUN_USD)
    assert budgets.research.cap_usd + budgets.judge.cap_usd <= Settings().cost_cap_usd
    assert numeric_types(output_schema(ChannelJudgeOutput)) == []
    assert schema_sha256() == "375b94f0d267a0d225587197547249534cff133c7ba082e4c3533c8f7a7ed8ee"


def test_the_cache_key_moves_with_the_prompt_schema_and_registry_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = ChannelJudgeConfig()
    pack_hash = fixture_input().pack_hash
    key = channel_judgement_key(pack_hash, channel_judge_manifest(config))
    assert key == channel_judgement_key(fixture_input().pack_hash, channel_judge_manifest(config))
    assert key == "3c8ce92fccc18f2151fb042706c9ed51b6fd0b9602edde261efe160a8cffcd14"
    other = SHIPPED_WORLD_REGISTRY.model_copy(update={"registry_version": "world-registry-x"})
    assert channel_judgement_key(pack_hash, channel_judge_manifest(config, other)) != key

    monkeypatch.setattr(
        judge_module, "load_world_prompt", lambda name: load_world_prompt(name) + " "
    )
    assert channel_judgement_key(pack_hash, channel_judge_manifest(config)) != key
    monkeypatch.setattr(judge_module, "load_world_prompt", load_world_prompt)
    monkeypatch.setattr(
        judge_module, "output_schema", lambda model: {**output_schema(model), "title": "other"}
    )
    assert channel_judgement_key(pack_hash, channel_judge_manifest(config)) != key


async def test_no_reserve_a_short_reserve_or_judging_off_make_no_call() -> None:
    source_input = fixture_input()
    budgets = world_budgets(Settings(judge_reserve_usd=0.0))
    assert (budgets.judge, budgets.judging) == (None, True)
    idle = Scripted(lambda key: answer())
    stopped = await judge_channels(source_input, idle, budgets.judge)
    short = await judge_channels(source_input, idle, RunBudget(0.30))
    assert idle.requests == []

    for outcome in (stopped, short):
        judged = outcome.judgement_set
        assert (outcome.calls, judged.flags, judged.skipped) == (
            0,
            [JudgementFlag.JUDGE_BUDGET],
            False,
        )
        assert all(c.flags == [JudgementFlag.JUDGE_BUDGET] for c in judged.channels)
        assert all(neutral_at_default(c) for c in judged.channels)
        assert judged.news.version_id is None
        status = channel_judge_status(judged)
        assert status.state is AgentState.STOPPED
        assert status.detail == "stopped: judge_budget"

    off = world_budgets(Settings(judge_enabled=False))
    assert (off.judge, off.judging) == (None, False)
    assert off.research.cap_usd == pytest.approx(Settings().cost_cap_usd)
    skipped = await judge_channels(source_input, idle, off.judge, enabled=off.judging)
    judged = skipped.judgement_set
    assert idle.requests == []
    assert (judged.skipped, judged.flags) == (True, [])
    assert all(c.flags == [] and neutral_at_default(c) for c in judged.channels)
    status = channel_judge_status(judged)
    assert (status.state, status.detail) == (AgentState.STOPPED, SKIPPED_DETAIL)


async def test_the_set_is_the_same_whatever_order_the_samples_arrive_in() -> None:
    oil = ["much_stronger", "stronger", "stronger"]
    texts = [GOOD, "Tanker traffic would tend to slow, as the cited report says.", GOOD]

    def payloads(order: Sequence[int]) -> Callable[[str], Json]:
        def payload(key: str) -> Json:
            k = order[int(key.rsplit(":", 1)[1])]
            changes: dict[tuple[str, Channel], Json] = {
                ("escalation", Channel.OIL): {
                    "strength": oil[k],
                    "confidence": "high" if k else "medium",
                    "rationale": texts[k],
                    "evidence_ids": [E_OIL],
                },
                ("yours", Channel.GOLD_HAVEN): {
                    "direction": ["same_as_history", "opposite", "same_as_history"][k],
                    "confidence": "medium",
                    "rationale": texts[k],
                    "evidence_ids": [E_GOLD],
                },
            }
            return answer(changes)

        return payload

    runs = []
    for order in ((0, 1, 2), (2, 0, 1), (1, 2, 0)):
        outcome = await judge_channels(
            fixture_input(), Scripted(payloads(order)), RunBudget(CHANNEL_JUDGE_RUN_USD)
        )
        runs.append(outcome.judgement_set.model_dump_json())
    assert runs[0] == runs[1] == runs[2]
