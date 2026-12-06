import re
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import IPv4Address

import pytest
from app_support import Runs, client_for, fake_app, fake_settings
from fastapi.testclient import TestClient

from ripple_app.api.app import TRUSTED_HOSTS
from ripple_app.api.server import BIND_HOSTS, is_loopback, require_loopback
from ripple_app.errors import ContainerError
from ripple_contracts.settings import Settings

HUGE = "9" * 25
ANY_V4 = str(IPv4Address(0))
NOT_PLAIN_DIGITS = ("-1", HUGE, "²", "+1", "1_000", " 1", "1 ", "", "-0", "1.0", "abc")


@dataclass(frozen=True)
class Finished:
    client: TestClient
    runs: Runs
    run_id: str


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Finished]:
    settings = fake_settings(tmp_path_factory.mktemp("hardening"))
    with client_for(fake_app(settings)) as client:
        runs = Runs(client)
        yield Finished(client, runs, runs.finished())


def test_after_must_be_plain_digits(finished: Finished) -> None:
    url = f"/api/runs/{finished.run_id}/events"
    for raw in NOT_PLAIN_DIGITS:
        response = finished.client.get(url, params={"after": raw})
        assert response.status_code == 400, raw
        assert response.json()["error"]["code"] == "invalid_request", raw
    assert finished.runs.frames(finished.run_id, "?after=0")[0]["id"] == "1"


def test_bad_last_event_id_replays_from_the_start(finished: Finished) -> None:
    for header in ("+3", "-4", HUGE, "1e3", "0x10"):
        frames = finished.runs.frames(finished.run_id, headers={"Last-Event-ID": header})
        assert frames[0]["id"] == "1", header


def test_snapshot_version_must_be_plain_digits(finished: Finished) -> None:
    for version in ("²", "-1", HUGE, "abc"):
        response = finished.client.get(f"/api/runs/{finished.run_id}/snapshots/{version}")
        assert response.status_code == 400, version
        assert response.json()["error"]["code"] == "bad_version", version
    assert finished.client.get("/api/runs/run_missing/snapshots/latest").status_code == 404


def test_value_version_must_be_plain_digits(finished: Finished) -> None:
    url = f"/api/runs/{finished.run_id}/values/n:nvda:mcap"
    for raw in NOT_PLAIN_DIGITS:
        response = finished.client.get(url, params={"version": raw})
        assert response.status_code == 400, raw
        assert response.json()["error"]["code"] == "bad_version", raw
    assert finished.client.get(url, params={"version": "2"}).status_code == 200


def test_unknown_value_id_is_400(finished: Finished) -> None:
    response = finished.client.get(f"/api/runs/{finished.run_id}/values/x:nothing")
    assert response.status_code == 400


def test_logged_snapshots_pick_the_requested_version(finished: Finished) -> None:
    for version in (0, 1, 2):
        body = finished.client.get(f"/api/runs/{finished.run_id}/snapshots/{version}").json()
        assert body["version"] == version
    assert finished.client.get(f"/api/runs/{finished.run_id}/snapshots/9").status_code == 404


def test_fork_with_unknown_parent_is_404_even_with_a_question(client: TestClient) -> None:
    body = {"question": "What if Nvidia's CEO left?", "parent_run_id": "run_missing"}
    response = client.post("/api/runs", json=body)
    assert response.status_code == 404


def test_untrusted_host_is_refused(settings: Settings) -> None:
    with TestClient(fake_app(settings), base_url="http://evil.example") as client:
        assert client.get("/api/health").status_code == 400
    with TestClient(fake_app(settings), base_url="http://localhost:8787") as client:
        assert client.get("/api/health").status_code == 200


def test_only_loopback_hosts_may_be_bound() -> None:
    for host in ("127.0.0.1", "localhost", "::1"):
        assert is_loopback(host), host
    for host in (ANY_V4, "127.0.0.2", "[::1]", "192.168.1.4", "example.com", ""):
        assert not is_loopback(host), host
    with pytest.raises(ContainerError, match=re.escape(ANY_V4)):
        require_loopback(ANY_V4)


def test_bind_hosts_match_the_trusted_host_header_list() -> None:
    assert {host.strip("[]") for host in TRUSTED_HOSTS} == BIND_HOSTS
