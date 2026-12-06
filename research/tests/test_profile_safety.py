import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import anthropic
import httpx2
import pytest

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.models import RunError, RunRequest
from ripple_contracts.profile import FilingDocumentRef, Registrant
from ripple_contracts.settings import Settings
from ripple_engine import create_engine
from ripple_research import create_orchestrator
from ripple_research.profile import ProfileServices, refresh_if_stale
from ripple_research.profile.templates import defined_aliases
from ripple_research.profile.xbrl import instance_facts
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.fake_profiles import InMemoryProfileStore
from ripple_testing.mini_kb import load_mini_kb
from ripple_testing.research import FIXTURES, FakeClock

INSTANCE = Path(__file__).parent / "profile_fixtures" / "anet_instance.xml"
YEAR_END = date(2026, 12, 31)
NOW = datetime(2027, 2, 20, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "declaration",
    [
        '<!DOCTYPE x [<!ENTITY big "boom">]>',
        '<!ENTITY big "boom">',
        "<!doctype x>",
    ],
)
def test_xbrl_refuses_declarations_anywhere_in_the_text(declaration: str) -> None:
    text = INSTANCE.read_text("utf-8")
    assert instance_facts(text, YEAR_END)
    head, body = text.split("\n", 1)
    padded = f"{head}\n<!-- {'x' * 10_000} -->\n{declaration}\n{body}"
    assert instance_facts(padded, YEAR_END) == []


def test_defined_aliases_must_belong_to_the_name() -> None:
    text = (
        'Arista Networks, Inc. ("Borrower"), Arista Networks, Inc. ("Zeta") and '
        'Taiwan Semiconductor Manufacturing Company Limited ("TSMC") and Arista Networks, '
        'Inc. ("Arista")'
    )
    names = ["Arista Networks, Inc.", "Taiwan Semiconductor Manufacturing Company Limited"]
    assert sorted(d.alias for d in defined_aliases(text, names)) == ["Arista", "TSMC"]


class BrokenIndex:
    def __init__(self, failure: BaseException | None) -> None:
        self.failure = failure
        self.calls = 0

    async def registrant(self, cik: str) -> Registrant:
        self.calls += 1
        if self.failure is not None:
            raise self.failure
        await asyncio.sleep(60)
        raise AssertionError(cik)

    async def filing_documents(self, url: str) -> list[FilingDocumentRef]:
        raise AssertionError(url)


def _services(index: BrokenIndex, clock: list[datetime], tmp_path: Path) -> ProfileServices:
    data = load_mini_kb()
    entities = [
        e.model_copy(update={"cik": "0000002488"}) if e.entity_id == "amd" else e
        for e in data.entities
    ]
    kb = InMemoryKB(data.model_copy(update={"entities": entities}))
    return ProfileServices(
        kb, InMemoryProfileStore(), FakeFilingSource(tmp_path), index, lambda: clock[0]
    )


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (None, "longer than 0.05 seconds"),
        (RuntimeError("socket closed"), "socket closed"),
        (KeyError("cik"), "'cik'"),
    ],
)
async def test_any_refresh_failure_is_a_stale_note_and_waits_before_retrying(
    failure: BaseException | None, reason: str, tmp_path: Path
) -> None:
    index = BrokenIndex(failure)
    clock = [NOW]
    services = _services(index, clock, tmp_path)
    report = await refresh_if_stale(services, "amd", stale_days=400, deadline_s=0.05)
    assert report is not None
    assert report.accession is None
    assert report.note is not None
    assert reason in report.note
    again = await refresh_if_stale(services, "amd", stale_days=400, deadline_s=0.05)
    assert again is not None
    assert again.note == report.note
    assert index.calls == 1
    clock[0] = NOW + timedelta(hours=7)
    await refresh_if_stale(services, "amd", stale_days=400, deadline_s=0.05)
    assert index.calls == 2


def _reply(payload: object) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_live",
            "type": "message",
            "role": "assistant",
            "model": "stub",
            "content": [{"type": "text", "text": json.dumps(payload)}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 200, "output_tokens": 40},
        },
    )


SHOCK: dict[str, object] = {
    "shock_class": "key_person_departure",
    "target_name": "Advanced Micro Devices",
    "onset": "sudden",
    "successor": None,
    "magnitude": None,
    "notes": [],
}


@pytest.mark.parametrize("mode", ["live", "offline"])
async def test_runs_refresh_the_target_only_when_live_and_never_wait_on_it(
    mode: Literal["live", "offline"], tmp_path: Path
) -> None:
    replies: list[object] = [SHOCK, {"assignments": []}]

    def client() -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(lambda _: _reply(replies.pop(0)))
        return anthropic.AsyncAnthropic(
            api_key="test-key", http_client=httpx2.AsyncClient(transport=transport), max_retries=0
        )

    index = BrokenIndex(None)
    services = _services(index, [NOW], tmp_path)
    settings = Settings(
        research_mode=mode,
        replay_speed=0.0,
        docs_dir=tmp_path,
        record_fixture_dir=tmp_path / "recorded",
        v0_runs=100,
        final_runs=200,
        profile_refresh_deadline_s=0.05,
    )
    orchestrator = create_orchestrator(
        services.kb,
        create_engine(),
        SnapshotViewer(),
        FakeFilingSource(tmp_path),
        settings,
        clock=FakeClock(),
        fixture_root=FIXTURES,
        credentials=lambda: mode == "live",
        client_factory=client,
        profiles=services,
    )
    request = RunRequest(run_id="run_0000000000f2", question="What if AMD's CEO left?")
    events = [e.event async for e in orchestrator.run(request)]
    stale = [e for e in events if isinstance(e, RunError) and e.code == "profile_stale"]
    assert events[-1].type == "run.done"
    assert index.calls == (1 if mode == "live" else 0)
    assert [e.recoverable for e in stale] == ([True] if mode == "live" else [])


async def test_cancelling_a_refresh_is_not_swallowed(tmp_path: Path) -> None:
    services = _services(BrokenIndex(None), [NOW], tmp_path)
    task = asyncio.create_task(refresh_if_stale(services, "amd", 400, 30.0))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
