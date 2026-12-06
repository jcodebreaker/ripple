import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

import anthropic
import httpx2
import pytest
from pydantic import BaseModel

from ripple_contracts.enums import JudgementFlag, PackMode
from ripple_contracts.judgement import is_neutral_link
from ripple_contracts.settings import Settings
from ripple_research.backends.base import CallRequest, CallResult, ProgressSink
from ripple_research.backends.live import LiveBackend
from ripple_research.judge.pack import JudgeInput, entity_names
from ripple_research.judge.runner import judge
from ripple_research.judge.seal import SealError, SealWriter, chain, seal_name
from ripple_research.run.judging import run_budgets
from ripple_research.state.context import JudgeServices
from ripple_testing import InMemoryKB, make_spec
from ripple_testing.fake_judgement import (
    FAKE_CREATED_AT,
    FAKE_FREEZE,
    fake_judgement_set,
    fake_pack,
)
from ripple_testing.judging import FakeApplier
from ripple_testing.research import FakeClock

type Json = dict[str, object]
SPEC = make_spec()
OPUS = "claude-opus-5-5"


def hypothetical() -> JudgeInput:
    names = {n.entity.entity_id: entity_names(n.entity) for n in SPEC.nodes}
    return JudgeInput(fake_pack(SPEC), names)


def batch(source: JudgeInput) -> Json:
    links = [
        {
            "edge_id": e.edge_id,
            "reach": "yes",
            "direction": "same",
            "strength": "typical",
            "timing": "next_session",
            "confidence": "medium",
            "mechanism": "demand_volume",
            "rationale": f"{e.dst_name} buys chips from Nvidia, so the news reaches it.",
            "link_evidence_ids": [x.evidence_id for x in e.evidence],
            "passage_ids": ["sp1"],
        }
        for e in source.pack.edges
    ]
    sector = {
        "call": "with_hub",
        "strength": "stronger",
        "confidence": "medium",
        "rationale": "Chip stocks tend to move with Nvidia on this kind of news.",
        "passage_ids": ["sp1"],
    }
    return {"links": links, "sector": sector}


class Scripted:
    def __init__(self, served: Callable[[str], str], payload: Json) -> None:
        self.served = served
        self.payload = payload
        self.keys: list[str] = []

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        self.keys.append(request.key)
        assert request.fallbacks is False
        served = self.served(request.key)
        output = request.output_type.model_validate(self.payload)
        return CallResult(output=output, model=served, served_model=served, cost_usd=0.02)

    async def aclose(self) -> None:
        return None


async def test_an_uninformed_pack_makes_no_calls() -> None:
    source = hypothetical()
    uninformed = JudgeInput(
        source.pack.model_copy(update={"mode": PackMode.HUB_DAY, "as_of": date(2026, 9, 9)}),
        source.names,
    )
    backend = Scripted(lambda key: OPUS, batch(source))
    outcome = await judge(uninformed, backend, FakeClock())
    assert backend.keys == []
    assert outcome.calls == 0
    assert outcome.judgement_set.flags == [JudgementFlag.CAUSE_UNKNOWN]
    assert all(is_neutral_link(link.effect) for link in outcome.judgement_set.links)


async def test_a_sample_from_another_model_is_dropped() -> None:
    source = hypothetical()
    backend = Scripted(
        lambda key: "claude-sonnet-5-5" if key.endswith(":2") else OPUS, batch(source)
    )
    outcome = await judge(source, backend, FakeClock())
    assert sorted(backend.keys) == ["link_judge:0:0", "link_judge:0:1", "link_judge:0:2"]
    assert outcome.failures == {"served_model": 1}
    assert outcome.judgement_set.served_models == [OPUS]
    assert all(len(link.samples) == 2 for link in outcome.judgement_set.links)
    assert outcome.judgement_set.flags == []


async def test_all_samples_from_another_model_leave_every_link_neutral() -> None:
    source = hypothetical()
    outcome = await judge(source, Scripted(lambda key: "other", batch(source)), FakeClock())
    assert outcome.judgement_set.flags == [JudgementFlag.JUDGE_FAILED]
    assert outcome.judgement_set.sector is None
    assert all(is_neutral_link(link.effect) for link in outcome.judgement_set.links)


def message(content: list[Json], stop: str) -> Json:
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": OPUS,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 1000,
            "output_tokens": 50,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }


class Stub:
    def __init__(self, response: Json) -> None:
        self.response = response
        self.bodies: list[Json] = []
        self.betas: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.betas.append(request.headers.get("anthropic-beta", ""))
        return httpx2.Response(200, json=self.response)


def live(stub: Stub) -> LiveBackend:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(stub)),
        max_retries=0,
    )
    return LiveBackend(client, FakeClock(), "run_stub")


@pytest.mark.parametrize(
    ("content", "stop", "failure"),
    [([], "refusal", "refused"), ([{"type": "text", "text": "{"}], "max_tokens", "truncated")],
)
async def test_refusals_and_cut_off_answers_leave_the_links_unread(
    content: list[Json], stop: str, failure: str
) -> None:
    stub = Stub(message(content, stop))
    outcome = await judge(hypothetical(), live(stub), FakeClock())
    assert outcome.failures == {failure: 3}
    assert outcome.judgement_set.flags == [JudgementFlag.JUDGE_FAILED]
    assert all(JudgementFlag.JUDGE_FAILED in link.flags for link in outcome.judgement_set.links)
    body = stub.bodies[0]
    assert body["model"] == OPUS
    assert "tools" not in body
    assert "fallbacks" not in body
    config = body["output_config"]
    assert isinstance(config, dict)
    assert config["effort"] == "medium"
    assert set(config) == {"effort", "format"}
    assert all("fallback" not in beta for beta in stub.betas)


@pytest.mark.parametrize(
    ("cap", "reserve", "research", "judging"),
    [(5.0, 1.25, 3.75, 1.25), (5.0, 0.0, 5.0, None), (1.0, 1.25, 1.0, None), (1.0, 1.0, 1.0, None)],
)
def test_the_judge_reserve_comes_out_of_the_run_cap(
    cap: float, reserve: float, research: float, judging: float | None
) -> None:
    settings = Settings(cost_cap_usd=cap, judge_reserve_usd=reserve)
    found, judge_budget = run_budgets(settings, JudgeServices(FakeApplier(), InMemoryKB()))
    assert found.cap_usd == research
    assert (judge_budget.cap_usd if judge_budget is not None else None) == judging


def test_no_reserve_is_taken_when_the_judge_cannot_run() -> None:
    found, judge_budget = run_budgets(Settings(cost_cap_usd=5.0), None)
    assert found.cap_usd == 5.0
    assert judge_budget is None
    disabled = Settings(cost_cap_usd=5.0, judge_enabled=False)
    found, judge_budget = run_budgets(disabled, JudgeServices(FakeApplier(), InMemoryKB()))
    assert found.cap_usd == 5.0
    assert judge_budget is None


def write_day(writer: SealWriter, day: date) -> None:
    pack = fake_pack(SPEC, day=day)
    judged = fake_judgement_set(SPEC, day=day)
    writer.write(pack, judged, FAKE_FREEZE, FAKE_CREATED_AT, FAKE_CREATED_AT)


def test_sealed_days_chain_and_are_never_rewritten(tmp_path: Path) -> None:
    writer = SealWriter(tmp_path)
    first, second = date(2026, 9, 9), date(2026, 10, 19)
    write_day(writer, first)
    write_day(writer, second)
    records = chain(tmp_path)
    assert [r.day for r in records] == [first, second]
    assert records[1].prev_hash == records[0].seal_hash
    with pytest.raises(SealError):
        write_day(writer, first)
    path = tmp_path / seal_name(first, "nvda")
    path.write_text(path.read_text("utf-8").replace('"medium"', '"high"'), "utf-8")
    with pytest.raises(SealError):
        chain(tmp_path)
