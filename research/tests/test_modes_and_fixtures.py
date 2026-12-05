import json
from datetime import date
from pathlib import Path
from typing import ClassVar

import anthropic
import httpx2
import pytest
from typer.testing import CliRunner

from ripple_contracts.enums import AgentRole, AgentState, Onset, ResearchMode, ShockClass, Successor
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.settings import Settings
from ripple_contracts.testing import FakeFilingSource, InMemoryKB
from ripple_research import resolve_research_mode
from ripple_research.backends.base import CallRequest
from ripple_research.backends.live import LiveBackend
from ripple_research.backends.record import FixtureRecorder, RecordingBackend, RecordingFilingSource
from ripple_research.backends.replay import ReplayBackend
from ripple_research.budget import AgentLimits
from ripple_research.cli import app
from ripple_research.errors import (
    FixtureInvalidError,
    FixtureKeyMissingError,
    UnsupportedQuestionError,
)
from ripple_research.fixtures import FixtureFilingSource, find_scenario, load_manifest
from ripple_research.mode import anthropic_credentials_present
from ripple_research.offline_parser import parse_question
from ripple_research.roles import OPUS
from ripple_research.schemas import Plan, StructuredShock
from ripple_research.shock_builder import apply_overrides, build_shock
from ripple_research.structurer import from_structured
from ripple_research.testing import FIXTURES, FakeClock

ENTITIES = InMemoryKB().list_entities()


@pytest.mark.parametrize(
    ("setting", "probe", "expected"),
    [
        ("live", False, ResearchMode.LIVE),
        ("offline", True, ResearchMode.OFFLINE),
        ("auto", True, ResearchMode.LIVE),
        ("auto", False, ResearchMode.OFFLINE),
    ],
)
def test_resolve_research_mode(setting: str, probe: bool, expected: ResearchMode) -> None:
    settings = Settings.model_validate({"research_mode": setting})
    assert resolve_research_mode(settings, lambda: probe) == expected


def test_empty_key_counts_as_absent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ANTHROPIC_PROFILE", raising=False)
    monkeypatch.delenv("ANTHROPIC_CONFIG_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert not anthropic_credentials_present()
    assert resolve_research_mode(Settings(research_mode="auto")) == ResearchMode.OFFLINE
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    assert resolve_research_mode(Settings(research_mode="auto")) == ResearchMode.LIVE


class ProbeClient:
    closed: ClassVar[list[bool]] = []

    def __init__(self, max_retries: int) -> None:
        self.api_key: str | None = None
        self.auth_token: str | None = None
        self.credentials: object | None = object()

    def __enter__(self) -> "ProbeClient":
        return self

    def __exit__(self, *details: object) -> None:
        ProbeClient.closed.append(True)


def test_credential_provider_counts_and_the_probe_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anthropic, "Anthropic", ProbeClient)
    assert anthropic_credentials_present()
    assert ProbeClient.closed == [True]


def test_a_broken_credential_config_counts_as_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    assert not anthropic_credentials_present()


@pytest.mark.parametrize(
    ("question", "shock_class", "target", "magnitude"),
    [
        ("What if Nvidia's CEO left?", ShockClass.KEY_PERSON_DEPARTURE, "nvda", None),
        (
            "What if the founder of Arista steps down?",
            ShockClass.KEY_PERSON_DEPARTURE,
            "anet",
            None,
        ),
        (
            "What if Microsoft cut data-center spending by 20%?",
            ShockClass.CUSTOMER_SPEND_CUT,
            "msft",
            0.2,
        ),
        ("What if Meta slashes capex 35 percent?", ShockClass.CUSTOMER_SPEND_CUT, "meta", 0.35),
        ("What if Microsoft reduces orders?", ShockClass.CUSTOMER_SPEND_CUT, "msft", 0.2),
    ],
)
def test_offline_parser(
    question: str, shock_class: ShockClass, target: str, magnitude: float | None
) -> None:
    parsed = parse_question(question, ENTITIES)
    assert parsed.shock_class == shock_class
    assert parsed.target.entity_id == target
    assert parsed.magnitude == (pytest.approx(magnitude) if magnitude is not None else None)


@pytest.mark.parametrize(
    "question",
    ["What if oil hits $120?", "What if Microsoft cut spending by 150%?", "What if a CEO left?"],
)
def test_offline_parser_rejects(question: str) -> None:
    with pytest.raises(UnsupportedQuestionError):
        parse_question(question, ENTITIES)


def test_shock_builder_and_overrides() -> None:
    parsed = parse_question("What if Microsoft cut spending by 12.5%?", ENTITIES)
    shock = build_shock("shk_1", "q", parsed, date(2026, 12, 4))
    assert shock.title == "What if Microsoft cut spending by 12.5%?"
    assert shock.features == {"onset": "sudden", "size": "small"}
    cut = next(a for a in shock.assumptions if a.key == "magnitude")
    assert cut.value == "0.125"
    assert [o.label for o in cut.options] == ["10%", "12.5%", "20%", "30%"]
    target = InMemoryKB().get_entity("msft")
    bigger = apply_overrides(shock, target, {"magnitude": "0.30", "onset": "planned"}, "shk_2")
    assert bigger.magnitude == pytest.approx(0.3)
    assert bigger.onset == Onset.PLANNED
    assert bigger.features["size"] == "large"
    for bad in ({"magnitude": "lots"}, {"magnitude": "2"}, {"colour": "red"}, {"onset": "never"}):
        with pytest.raises(ValidationFailed):
            apply_overrides(shock, target, bad, "shk_3")
    kp = build_shock(
        "shk_4", "q", parse_question("What if Nvidia's CEO left?", ENTITIES), date(2026, 12, 4)
    )
    assert kp.title == "What if Nvidia's CEO left?"
    assert kp.successor == Successor.INSIDER
    assert kp.features["founder"] == "yes"


def test_live_structurer_output_is_checked() -> None:
    msft = [e for e in ENTITIES if e.entity_id == "msft"]
    proposed = StructuredShock(
        shock_class="customer_spend_cut",
        target_name="Microsoft",
        onset="sudden",
        successor=None,
        magnitude=0.5,
        notes=[],
    )
    parsed = from_structured("What if Microsoft cut spending by 20%?", proposed, msft)
    assert parsed.magnitude == pytest.approx(0.2)
    unsupported = proposed.model_copy(update={"shock_class": "unsupported"})
    with pytest.raises(UnsupportedQuestionError):
        from_structured("q", unsupported, msft)
    person = StructuredShock(
        shock_class="key_person_departure",
        target_name="Microsoft",
        onset="planned",
        successor="unnamed",
        magnitude=None,
        notes=["n"],
    )
    assert from_structured("q", person, msft).successor == Successor.INSIDER


async def noop(state: AgentState, detail: str) -> None:
    return None


def plan_request() -> CallRequest[Plan]:
    return CallRequest(
        key="planner:1:0",
        role=AgentRole.PLANNER,
        model=OPUS,
        effort="high",
        system="s",
        user="u",
        output_type=Plan,
        limits=AgentLimits(0, 60.0, 4000, 1.0),
        max_tokens=16_000,
    )


async def test_recording_round_trips_into_replay(tmp_path: Path, clock: FakeClock) -> None:
    plan = {"assignments": [{"agent_role": "player_profiler", "slot_ids": ["p"], "guidance": "g"}]}
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": OPUS,
        "content": [{"type": "text", "text": json.dumps(plan)}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json=body))
        ),
        max_retries=0,
    )
    recorder = FixtureRecorder()
    recording = RecordingBackend(LiveBackend(client, clock), recorder, clock)
    live = await recording.call(plan_request(), noop)
    source_dir = tmp_path / "filings"
    source_dir.mkdir()
    (source_dir / "doc.txt").write_text("Example filing text about NVIDIA.", "utf-8")
    filings = RecordingFilingSource(FakeFilingSource(source_dir), recorder)
    document, text = await filings.fetch("https://filings.example.test/doc.txt")
    assert await filings.search("nvidia", [], [], 5)
    directory = recorder.write(tmp_path / "out", ShockClass.KEY_PERSON_DEPARTURE, "nvda", "q")
    manifest = load_manifest(directory)
    assert "test-key" not in (directory / "manifest.json").read_text("utf-8")
    replayed = await ReplayBackend(manifest, 0.0, clock).call(plan_request(), noop)
    assert replayed.output == live.output
    assert live.model == OPUS
    assert replayed.model == f"replay:{OPUS}"
    assert manifest.calls[0].model == OPUS
    stored, stored_text = await FixtureFilingSource(directory, manifest, clock).fetch(document.url)
    assert stored_text == text
    assert stored.sha256 == document.sha256
    assert find_scenario(tmp_path / "out", ShockClass.KEY_PERSON_DEPARTURE, "nvda") == directory


async def test_replay_errors_and_steps(clock: FakeClock) -> None:
    manifest = load_manifest(FIXTURES / "nvda_ceo_departure")
    replay = ReplayBackend(manifest, 1.0, clock)
    with pytest.raises(FixtureKeyMissingError, match="planner:9:0"):
        await replay.call(CallRequest(**{**plan_request().__dict__, "key": "planner:9:0"}), noop)
    seen: list[str] = []

    async def progress(state: AgentState, detail: str) -> None:
        seen.append(detail)

    link = CallRequest(**{**plan_request().__dict__, "key": "link_researcher:1:0"})
    with pytest.raises(FixtureInvalidError):
        await replay.call(link, progress)
    assert len(seen) == 4
    assert clock.monotonic() == pytest.approx(21.0)
    planned = await replay.call(plan_request(), noop)
    assert planned.model == "hand-authored"
    await replay.aclose()


async def test_fixture_source_checks_hashes(tmp_path: Path, clock: FakeClock) -> None:
    source = FIXTURES / "msft_capex_cut"
    manifest = load_manifest(source)
    files = FixtureFilingSource(source, manifest, clock)
    hits = await files.search("Arista Microsoft", ["10-K"], [], 5)
    assert hits
    with pytest.raises(NotFoundError):
        await files.fetch("https://www.sec.gov/unknown")
    broken = tmp_path / "broken"
    (broken / "docs").mkdir(parents=True)
    first = manifest.documents[0]
    (broken / "docs" / f"{first.sha256}.txt").write_text("tampered", "utf-8")
    with pytest.raises(FixtureInvalidError):
        await FixtureFilingSource(broken, manifest, clock).fetch(first.url)
    with pytest.raises(FixtureInvalidError):
        load_manifest(broken)
    assert find_scenario(tmp_path / "missing", ShockClass.CUSTOMER_SPEND_CUT, "msft") is None


def test_cli_runs_offline_with_fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIPPLE_REPLAY_SPEED", "0")
    monkeypatch.setenv("RIPPLE_V0_RUNS", "100")
    monkeypatch.setenv("RIPPLE_FINAL_RUNS", "200")
    out = tmp_path / "events.jsonl"
    result = CliRunner().invoke(
        app, ["run", "What if Nvidia's CEO left?", "--offline", "--fakes", "--jsonl", str(out)]
    )
    assert result.exit_code == 0, result.output
    lines = out.read_text("utf-8").splitlines()
    assert json.loads(lines[0])["event"]["type"] == "run.started"
    assert json.loads(lines[-1])["event"]["type"] == "run.done"
